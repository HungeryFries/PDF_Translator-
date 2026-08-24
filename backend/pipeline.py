"""Translation pipeline orchestration."""

from __future__ import annotations

import asyncio
from pathlib import Path

from backend.jobs import job_store
from backend.persistence import (
    load_chapter_progress,
    save_chapter_progress,
)
from config.settings import get_settings
from dictionary.loader import load_dictionaries
from layout.chapters import detect_chapters
from models.job import JobStatus
from pdf.extractor import extract_document
from pdf.rebuild import rebuild_translated_pdf
from translator.service import TranslationService
from utils.logging_setup import get_logger
from utils.progress import ProgressTracker

logger = get_logger(__name__)


async def run_demo_progress(job_id: str) -> None:
    """Emit staged fake progress so Stage 1 SSE wiring can be verified."""
    stages = [
        (10, "extracting", "Extracting pages..."),
        (25, "detecting_chapters", "Detecting chapters..."),
        (45, "translating", "Translating Chapter 1..."),
        (70, "rebuilding", "Rebuilding PDF..."),
        (90, "saving", "Saving..."),
        (100, "completed", "Finished."),
    ]
    await job_store.set_status(job_id, JobStatus.EXTRACTING)
    for percent, stage, message in stages:
        await job_store.progress(job_id, float(percent), stage, message)
        await job_store.log(job_id, message)
        await asyncio.sleep(0.4)
    await job_store.set_status(job_id, JobStatus.COMPLETED)


async def run_translation_pipeline(job_id: str) -> None:
    """Full extract → chapter detect → translate → rebuild pipeline."""
    settings = get_settings()
    job = await job_store.get(job_id)
    if not job:
        return

    tracker = ProgressTracker(total_units=100.0)
    source = Path(job.source_path)
    direction = job.direction

    try:
        await job_store.wait_while_paused(job_id)
        await job_store.set_status(job_id, JobStatus.EXTRACTING)
        await job_store.progress(job_id, 5.0, "extracting", "Extracting pages...")
        await job_store.log(job_id, "Extracting text blocks, images, and layout...")

        document = await asyncio.to_thread(extract_document, source, settings)
        job.page_count = document.page_count
        await job_store.update(job)
        await job_store.log(job_id, f"Found {document.page_count} pages.")
        tracker.update(15)
        await job_store.progress(
            job_id,
            tracker.percent,
            "extracting",
            "Extraction complete.",
            tracker.eta_seconds(),
        )

        await job_store.wait_while_paused(job_id)
        await job_store.set_status(job_id, JobStatus.DETECTING_CHAPTERS)
        await job_store.progress(job_id, 18.0, "detecting_chapters", "Detecting chapters...")
        document.chapters = await asyncio.to_thread(detect_chapters, document, settings)
        job.chapter_count = len(document.chapters)
        await job_store.update(job)
        await job_store.log(job_id, f"Found {len(document.chapters)} chapters.")
        tracker.update(25)
        await job_store.progress(
            job_id,
            tracker.percent,
            "detecting_chapters",
            f"Detected {len(document.chapters)} chapters.",
            tracker.eta_seconds(),
        )

        glossary: dict[str, str] = {}
        if settings.features.dictionary_enabled:
            await job_store.log(job_id, "Loading dictionary...")
            glossary = await asyncio.to_thread(load_dictionaries, settings.dictionary_path)
            if glossary:
                await job_store.log(job_id, f"Loaded {len(glossary)} dictionary entries.")
            else:
                await job_store.log(job_id, "Dictionary folder empty or missing — continuing without glossary.")

        await job_store.set_status(job_id, JobStatus.TRANSLATING)
        translator = TranslationService(
            settings=settings,
            on_log=lambda msg: _sync_log(job_id, msg),
            on_checkpoint=lambda: job_store.wait_while_paused(job_id),
        )

        fingerprint = _source_fingerprint(source, document.page_count, len(document.chapters))
        saved_progress = load_chapter_progress(job_id)
        if (
            saved_progress
            and saved_progress.get("fingerprint") == fingerprint
            and saved_progress.get("source_path") == str(source)
        ):
            cached_chapters = saved_progress.get("chapters") or {}
        else:
            cached_chapters = {}

        chapter_count = max(1, len(document.chapters))
        for index, chapter in enumerate(document.chapters):
            await job_store.wait_while_paused(job_id)
            # Restore translating status after resume if needed.
            job = await job_store.get(job_id)
            if job and job.status != JobStatus.TRANSLATING and job.status != JobStatus.PAUSED:
                await job_store.set_status(job_id, JobStatus.TRANSLATING)

            base = 25.0
            span = 50.0
            percent = base + (span * (index / chapter_count))

            cached = cached_chapters.get(chapter.id) or cached_chapters.get(str(index))
            if isinstance(cached, dict):
                cached_text = (cached.get("translated_text") or "").strip()
            elif isinstance(cached, str):
                cached_text = cached.strip()
            else:
                cached_text = ""

            if cached_text:
                await job_store.log(
                    job_id,
                    f"Skipping Chapter {index + 1} (already translated).",
                )
                chapter.translated_text = cached_text
                _map_chapter_translations(document, chapter, cached_text)
                tracker.update(25 + (50 * ((index + 1) / chapter_count)))
                await job_store.progress(
                    job_id,
                    percent,
                    "translating",
                    f"Skipped Chapter {index + 1}/{chapter_count} (cached).",
                    tracker.eta_seconds(),
                )
                continue

            stage_msg = f"Translating Chapter {index + 1}/{chapter_count}: {chapter.title}"
            await job_store.progress(
                job_id,
                percent,
                "translating",
                stage_msg,
                tracker.eta_seconds(),
            )
            await job_store.log(job_id, stage_msg)

            translated = await translator.translate_chapter(
                chapter_text=chapter.source_text,
                direction=direction,
                glossary=glossary,
                chapter_title=chapter.title,
            )
            chapter.translated_text = translated
            _map_chapter_translations(document, chapter, translated)

            chapters_payload = {
                ch.id: {
                    "title": ch.title,
                    "translated_text": ch.translated_text,
                }
                for ch in document.chapters
                if ch.translated_text
            }
            save_chapter_progress(
                job_id,
                source_path=str(source),
                fingerprint=fingerprint,
                chapters=chapters_payload,
            )

            tracker.update(25 + (50 * ((index + 1) / chapter_count)))
            await job_store.log(job_id, f"Chapter {index + 1} translated.")

        await job_store.wait_while_paused(job_id)
        await job_store.set_status(job_id, JobStatus.REBUILDING)
        await job_store.progress(job_id, 80.0, "rebuilding", "Rebuilding PDF...")
        await job_store.log(job_id, "Rebuilding pages with translated text...")

        settings.output_path.mkdir(parents=True, exist_ok=True)
        out_name = f"{Path(job.source_filename).stem}_translated.pdf"
        output_path = settings.output_path / f"{job_id[:8]}_{out_name}"

        import queue

        log_queue: queue.Queue[str] = queue.Queue()

        def enqueue_log(message: str) -> None:
            log_queue.put(message)

        rebuild_task = asyncio.create_task(
            asyncio.to_thread(
                rebuild_translated_pdf,
                source,
                document,
                output_path,
                settings,
                enqueue_log,
                direction,
            )
        )
        while not rebuild_task.done():
            while True:
                try:
                    await job_store.log(job_id, log_queue.get_nowait())
                except queue.Empty:
                    break
            await asyncio.sleep(0.05)
        await rebuild_task
        while True:
            try:
                await job_store.log(job_id, log_queue.get_nowait())
            except queue.Empty:
                break

        await job_store.set_status(job_id, JobStatus.SAVING)
        await job_store.progress(job_id, 95.0, "saving", "Saving...")
        job.output_path = str(output_path)
        await job_store.update(job)
        await job_store.log(job_id, f"Saved: {output_path.name}")

        await job_store.progress(job_id, 100.0, "completed", "Finished.")
        await job_store.log(job_id, "Finished.")
        await job_store.set_status(job_id, JobStatus.COMPLETED)

    except Exception as exc:
        logger.exception("Pipeline failed for job %s", job_id)
        job = await job_store.get(job_id)
        if job:
            job.error = str(exc)
            await job_store.update(job)
        await job_store.log(job_id, f"Error: {exc}", level="ERROR")
        await job_store.progress(job_id, tracker.percent, "failed", str(exc))
        await job_store.set_status(job_id, JobStatus.FAILED)


def _source_fingerprint(source: Path, page_count: int, chapter_count: int) -> str:
    try:
        mtime = source.stat().st_mtime_ns
        size = source.stat().st_size
    except OSError:
        mtime = 0
        size = 0
    return f"{source.resolve()}|{size}|{mtime}|{page_count}|{chapter_count}"


def _sync_log(job_id: str, message: str) -> None:
    """Schedule an async log from sync provider callbacks when a loop is running."""
    try:
        loop = asyncio.get_running_loop()
        loop.create_task(job_store.log(job_id, message))
    except RuntimeError:
        logger.info("[%s] %s", job_id[:8], message)


def _map_chapter_translations(document, chapter, translated_chapter: str) -> None:
    """Split translated chapter text back onto source blocks by order.

    Blocks marked do_not_translate keep their original text. Remaining blocks
    receive sequential segments from the translated chapter, preserving rough
    paragraph boundaries when possible.
    """
    blocks = document.blocks_by_id()
    ordered = [blocks[bid] for bid in chapter.block_ids if bid in blocks]
    translatable = [b for b in ordered if not b.do_not_translate and b.text.strip()]

    # Prefer paragraph-aligned splitting on blank lines.
    segments = [seg.strip() for seg in translated_chapter.split("\n\n") if seg.strip()]
    if len(segments) == len(translatable):
        for block, seg in zip(translatable, segments, strict=True):
            block.translated_text = seg
        return

    # Fallback: proportional character allocation.
    if not translatable:
        return
    total_src = sum(len(b.text) for b in translatable) or 1
    cursor = 0
    text = translated_chapter.strip()
    for index, block in enumerate(translatable):
        if index == len(translatable) - 1:
            block.translated_text = text[cursor:].strip() or text
            break
        share = max(1, int(len(text) * (len(block.text) / total_src)))
        # Prefer breaking on whitespace near the share boundary.
        end = min(len(text), cursor + share)
        space = text.rfind(" ", cursor, end + 40)
        if space > cursor:
            end = space
        block.translated_text = text[cursor:end].strip()
        cursor = end
