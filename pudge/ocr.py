from __future__ import annotations

import gc
import hashlib
import json
import logging
import platform
import re
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from .branding import APP_SLUG
from typing import Iterable

from PIL import Image

from .fsutil import atomic_write_json
from .subtitle_formats import write_exact_srt
from .pgs import (
    END_SEGMENT,
    HEADER_SIZE,
    ODS_SEGMENT,
    PCS_SEGMENT,
    PDS_SEGMENT,
    PGS_MAGIC,
    PGSSegment,
)

logger = logging.getLogger(__name__)


class OCRUnavailableError(RuntimeError):
    pass


class OCRConversionError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class OCRCue:
    start: float
    end: float
    text: str


@dataclass(frozen=True, slots=True)
class _VisionTextRow:
    y: float
    x: float
    width: float
    height: float
    text: str

    @property
    def right(self) -> float:
        return self.x + self.width

    @property
    def top(self) -> float:
        return self.y + self.height


def _kana_ratio(value: str) -> float:
    meaningful = [
        ch for ch in value if ch.isalnum() or "\u3040" <= ch <= "\u30ff" or "\u4e00" <= ch <= "\u9fff"
    ]
    if not meaningful:
        return 0.0
    kana = sum(1 for ch in meaningful if "\u3040" <= ch <= "\u30ff")
    return kana / len(meaningful)


def _filter_probable_furigana_rows(rows: list[_VisionTextRow]) -> list[_VisionTextRow]:
    """Drop small kana readings positioned immediately above larger base text.

    Apple Vision often exposes furigana/ruby as an independent text observation.
    Joining those observations verbatim produces subtitles such as three short
    lines of readings followed by the actual dialogue.  Geometry is much safer
    than text-only deletion: a row is removed only when it is substantially
    smaller, mostly kana, horizontally overlaps a larger row, and sits directly
    above it.
    """
    if len(rows) < 2:
        return rows
    drop: set[int] = set()
    for index, row in enumerate(rows):
        text = row.text.strip()
        if len(text) > 24 or _kana_ratio(text) < 0.58:
            continue
        for base_index, base in enumerate(rows):
            if base_index == index or base.height <= 0 or row.height <= 0:
                continue
            # Ruby is normally around half to two-thirds of the base glyph size.
            if row.height > base.height * 0.74:
                continue
            overlap = max(0.0, min(row.right, base.right) - max(row.x, base.x))
            if overlap < min(row.width, base.width) * 0.42:
                continue
            # VN coordinates are bottom-origin.  Candidate must be above the
            # base row, but allow a small amount of box overlap from OCR.
            vertical_gap = row.y - base.top
            if vertical_gap < -base.height * 0.22:
                continue
            if vertical_gap > base.height * 1.35:
                continue
            if row.width > base.width * 1.25:
                continue
            drop.add(index)
            break
    return [row for index, row in enumerate(rows) if index not in drop]


@dataclass(slots=True)
class _ObjectBitmap:
    width: int
    height: int
    data: bytes


@dataclass(slots=True)
class _CompositionObject:
    object_id: int
    x: int
    y: int


@dataclass(slots=True)
class _Composition:
    time_seconds: float
    width: int
    height: int
    palette_id: int
    objects: list[_CompositionObject]


def _parse_palette(payload: bytes) -> tuple[int, dict[int, tuple[int, int, int, int]]]:
    if len(payload) < 2:
        return 0, {}
    palette_id = payload[0]
    colors: dict[int, tuple[int, int, int, int]] = {}
    for offset in range(2, len(payload) - 4, 5):
        index, y, cr, cb, alpha = payload[offset : offset + 5]
        # ITU-R BT.601 conversion used by Blu-ray subtitle palettes.
        yf = 1.164 * (y - 16)
        r = round(yf + 1.596 * (cr - 128))
        g = round(yf - 0.392 * (cb - 128) - 0.813 * (cr - 128))
        b = round(yf + 2.017 * (cb - 128))
        colors[index] = (
            max(0, min(255, r)),
            max(0, min(255, g)),
            max(0, min(255, b)),
            int(alpha),
        )
    return palette_id, colors


def _parse_composition(payload: bytes, time_seconds: float) -> _Composition | None:
    if len(payload) < 11:
        return None
    width = int.from_bytes(payload[0:2], "big")
    height = int.from_bytes(payload[2:4], "big")
    palette_id = payload[9]
    count = payload[10]
    offset = 11
    objects: list[_CompositionObject] = []
    for _ in range(count):
        if offset + 8 > len(payload):
            break
        object_id = int.from_bytes(payload[offset : offset + 2], "big")
        cropped = bool(payload[offset + 3] & 0x80)
        x = int.from_bytes(payload[offset + 4 : offset + 6], "big")
        y = int.from_bytes(payload[offset + 6 : offset + 8], "big")
        offset += 8
        if cropped:
            offset += 8
        objects.append(_CompositionObject(object_id=object_id, x=x, y=y))
    return _Composition(
        time_seconds=time_seconds,
        width=width,
        height=height,
        palette_id=palette_id,
        objects=objects,
    )


def _consume_object_segment(
    payload: bytes,
    chunks: dict[int, bytearray],
    bitmaps: dict[int, _ObjectBitmap],
) -> None:
    if len(payload) < 4:
        return
    object_id = int.from_bytes(payload[0:2], "big")
    sequence = payload[3]
    offset = 4
    first = bool(sequence & 0x80)
    last = bool(sequence & 0x40)
    if first:
        if len(payload) < 11:
            return
        _data_length = int.from_bytes(payload[4:7], "big")
        width = int.from_bytes(payload[7:9], "big")
        height = int.from_bytes(payload[9:11], "big")
        offset = 11
        chunks[object_id] = bytearray()
        bitmaps[object_id] = _ObjectBitmap(width=width, height=height, data=b"")
    if object_id not in chunks:
        chunks[object_id] = bytearray()
    chunks[object_id].extend(payload[offset:])
    if last and object_id in bitmaps:
        bitmap = bitmaps[object_id]
        bitmaps[object_id] = _ObjectBitmap(
            width=bitmap.width,
            height=bitmap.height,
            data=bytes(chunks.pop(object_id, b"")),
        )


def _decode_rle(bitmap: _ObjectBitmap, palette: dict[int, tuple[int, int, int, int]]) -> Image.Image:
    """Decode one PGS object with bounded memory.

    The old implementation created one Python tuple per pixel before handing
    the image to Pillow. A large bitmap could therefore consume hundreds of
    megabytes even though the final RGBA buffer is only four bytes per pixel.
    """
    width = max(1, int(bitmap.width))
    height = max(1, int(bitmap.height))
    pixels = bytearray(width * height * 4)
    data = bitmap.data
    x = y = offset = 0

    def draw(index: int, length: int) -> None:
        nonlocal x, y
        remaining = max(0, int(length))
        color = bytes(palette.get(index, (255, 255, 255, 255 if index else 0)))
        while remaining > 0 and y < height:
            if x >= width:
                x = 0
                y += 1
                continue
            run = min(remaining, width - x)
            start = (y * width + x) * 4
            pixels[start : start + run * 4] = color * run
            x += run
            remaining -= run

    while offset < len(data) and y < height:
        value = data[offset]
        offset += 1
        if value:
            draw(value, 1)
            continue
        if offset >= len(data):
            break
        control = data[offset]
        offset += 1
        if control == 0:
            x = 0
            y += 1
            continue
        if control & 0x40:
            if offset >= len(data):
                break
            length = ((control & 0x3F) << 8) | data[offset]
            offset += 1
        else:
            length = control & 0x3F
        if control & 0x80:
            if offset >= len(data):
                break
            index = data[offset]
            offset += 1
        else:
            index = 0
        draw(index, length)
    return Image.frombytes("RGBA", (width, height), bytes(pixels))


def _iter_pgs_file_segments(path: Path) -> Iterable[PGSSegment]:
    """Stream raw PGS segments instead of reading the whole SUP into RAM."""
    offset = 0
    with path.open("rb") as handle:
        while True:
            header = handle.read(HEADER_SIZE)
            if not header:
                break
            if len(header) != HEADER_SIZE:
                raise OCRConversionError(f"truncated PGS header at byte {offset}")
            if header[:2] != PGS_MAGIC:
                raise OCRConversionError(f"missing PG magic at byte {offset}")
            pts = int.from_bytes(header[2:6], "big")
            dts = int.from_bytes(header[6:10], "big")
            segment_type = header[10]
            payload_length = int.from_bytes(header[11:13], "big")
            payload = handle.read(payload_length)
            if len(payload) != payload_length:
                raise OCRConversionError(f"truncated PGS payload at byte {offset}")
            yield PGSSegment(
                offset=offset,
                pts=pts,
                dts=dts,
                segment_type=segment_type,
                payload_length=payload_length,
                payload=payload,
            )
            offset += HEADER_SIZE + payload_length


# The widest PGS display or object drawn (a disc's display is 1920 x 1080, UHD 3840 x 2160): a
# damaged segment can claim up to 65535 x 65535, a 17 GB canvas or bitmap for one display.
_PGS_MAX_DIMENSION = 4096


def iter_pgs_compositions(path: Path) -> Iterable[tuple[float, Image.Image | None]]:
    """Yield one rendered PGS display at a time.

    v38 materialized every full-frame composition in a list before OCR. A long
    movie with thousands of PGS updates could therefore retain tens of GB of
    PIL image buffers. Streaming keeps only the current display in memory.
    """
    palettes: dict[int, dict[int, tuple[int, int, int, int]]] = {}
    objects: dict[int, _ObjectBitmap] = {}
    chunks: dict[int, bytearray] = {}
    current: _Composition | None = None

    for segment in _iter_pgs_file_segments(path):
        if segment.segment_type == PCS_SEGMENT:
            # Epoch Start (0x80) starts a self-contained display epoch. Drop
            # old object/palette payloads so a multi-hour file cannot grow the
            # object cache forever.
            if len(segment.payload) >= 8 and segment.payload[7] & 0x80:
                palettes.clear()
                objects.clear()
                chunks.clear()
            current = _parse_composition(segment.payload, segment.time_seconds)
        elif segment.segment_type == PDS_SEGMENT:
            palette_id, colors = _parse_palette(segment.payload)
            if colors:
                palettes[palette_id] = colors
        elif segment.segment_type == ODS_SEGMENT:
            _consume_object_segment(segment.payload, chunks, objects)
        elif segment.segment_type == END_SEGMENT and current is not None:
            if not current.objects or max(current.width, current.height) > _PGS_MAX_DIMENSION:
                # Nothing shown (an oversized display is a damaged one: not drawn).
                yield current.time_seconds, None
                current = None
                continue
            canvas = Image.new("RGBA", (max(1, current.width), max(1, current.height)))
            palette = palettes.get(current.palette_id, {})
            rendered = False
            for item in current.objects:
                bitmap = objects.get(item.object_id)
                if bitmap is None or not bitmap.data:
                    continue
                if max(bitmap.width, bitmap.height) > _PGS_MAX_DIMENSION:
                    continue  # a damaged object (see _PGS_MAX_DIMENSION)
                layer = _decode_rle(bitmap, palette)
                try:
                    canvas.alpha_composite(layer, (item.x, item.y))
                finally:
                    layer.close()
                rendered = True
            if rendered:
                yield current.time_seconds, canvas
            else:
                canvas.close()
                yield current.time_seconds, None
            current = None


def _recognition_scale(size: tuple[int, int]) -> int:
    """How much larger Vision gets a picture of text. A window of a Retina screen or a big display
    has its letters large enough: twice as large it took four times as long for the same text."""
    longest = max(size)
    return 1 if longest >= 2000 else 2 if longest >= 900 else 3


def _vision_recognize(image: Image.Image) -> str:
    if platform.system() != "Darwin":
        raise OCRUnavailableError("Apple Vision OCR is available only on macOS")
    try:
        import Vision  # type: ignore
        import objc  # type: ignore
        from Foundation import NSURL  # type: ignore
    except ImportError as exc:
        raise OCRUnavailableError("pyobjc-framework-Vision is not installed") from exc

    bbox = image.getbbox()
    if bbox is None:
        return ""
    cropped: Image.Image | None = None
    resized: Image.Image | None = None
    background: Image.Image | None = None
    try:
        with objc.autorelease_pool():
            cropped = image.crop(bbox)
            scale = _recognition_scale(cropped.size)
            resized = cropped.resize(
                (cropped.width * scale, cropped.height * scale),
                Image.Resampling.LANCZOS,
            )
            background = Image.new("RGB", resized.size, "black")
            background.paste(resized, mask=resized.getchannel("A"))

            with tempfile.TemporaryDirectory(prefix=f"{APP_SLUG}-ocr-") as temp_dir:
                image_path = Path(temp_dir) / "subtitle.png"
                background.save(image_path)
                request = Vision.VNRecognizeTextRequest.alloc().init()
                request.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
                request.setRecognitionLanguages_(["ja-JP"])
                request.setUsesLanguageCorrection_(True)
                handler = Vision.VNImageRequestHandler.alloc().initWithURL_options_(
                    NSURL.fileURLWithPath_(str(image_path)), None
                )
                success, error = handler.performRequests_error_([request], None)
                if not success:
                    raise OCRConversionError(str(error or "Vision request failed"))
                rows: list[_VisionTextRow] = []
                for observation in request.results() or []:
                    candidates = observation.topCandidates_(1)
                    if not candidates:
                        continue
                    text = str(candidates[0].string()).strip()
                    if not text:
                        continue
                    box = observation.boundingBox()
                    rows.append(
                        _VisionTextRow(
                            y=float(box.origin.y),
                            x=float(box.origin.x),
                            width=float(box.size.width),
                            height=float(box.size.height),
                            text=text,
                        )
                    )
                rows = _filter_probable_furigana_rows(rows)
                rows.sort(key=lambda item: (-item.y, item.x))
                return "\n".join(item.text for item in rows).strip()
    finally:
        if background is not None:
            background.close()
        if resized is not None:
            resized.close()
        if cropped is not None:
            cropped.close()


def _normalize_ocr_text(value: str) -> str:
    lines = []
    for line in value.replace("\r", "\n").splitlines():
        line = re.sub(r"[ \t\u3000]+", " ", line).strip()
        if line:
            lines.append(line)
    return "\n".join(lines)


# Extracting one PGS track reads the whole video. A stalled network volume must
# not hold the heavy-work slot forever: 2x the running time, at least 15 min.
PGS_EXTRACT_MIN_TIMEOUT_SECONDS = 15 * 60.0
PGS_EXTRACT_TIMEOUT_PER_MEDIA_SECOND = 2.0
PGS_EXTRACT_UNKNOWN_DURATION_TIMEOUT_SECONDS = 4 * 3600.0
_DURATION_PROBE_TIMEOUT_SECONDS = 60.0


def _media_duration_seconds(video: Path, ffprobe_path: str) -> float | None:
    try:
        completed = subprocess.run(
            [
                ffprobe_path,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(video),
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=_DURATION_PROBE_TIMEOUT_SECONDS,
        )
        duration = float(completed.stdout.strip().splitlines()[0])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None
    return duration if duration > 0 else None


def pgs_extract_timeout_seconds(duration_seconds: float | None) -> float:
    if not duration_seconds or duration_seconds <= 0:
        return PGS_EXTRACT_UNKNOWN_DURATION_TIMEOUT_SECONDS
    return max(
        PGS_EXTRACT_MIN_TIMEOUT_SECONDS, float(duration_seconds) * PGS_EXTRACT_TIMEOUT_PER_MEDIA_SECOND
    )


def _default_ffprobe(ffmpeg_path: str) -> str:
    sibling = Path(ffmpeg_path).with_name("ffprobe")
    return str(sibling) if sibling.parent != Path(".") and sibling.is_file() else "ffprobe"


def extract_embedded_pgs(
    video: Path,
    stream_index: int,
    destination: Path,
    *,
    ffmpeg_path: str,
    timeout_seconds: float | None = None,
) -> Path:
    destination.parent.mkdir(parents=True, exist_ok=True)
    command = [
        ffmpeg_path,
        "-v",
        "error",
        "-y",
        "-i",
        str(video),
        "-map",
        f"0:{int(stream_index)}",
        "-c:s",
        "copy",
        str(destination),
    ]
    try:
        subprocess.run(command, check=True, capture_output=True, timeout=timeout_seconds)
    except subprocess.TimeoutExpired as exc:
        destination.unlink(missing_ok=True)
        logger.warning(
            "FAIL step=subtitle.ocr_extract video=%s reason=timeout timeout_s=%.0f",
            video.name,
            float(timeout_seconds or 0),
        )
        raise OCRConversionError(
            f"Extracting embedded bitmap subtitles timed out after {int(timeout_seconds or 0)} s"
        ) from exc
    except (OSError, subprocess.CalledProcessError) as exc:
        stderr = getattr(exc, "stderr", b"")
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", errors="replace")
        raise OCRConversionError(f"Could not extract embedded bitmap subtitles: {stderr or exc}") from exc
    return destination


def _srt_cues(path: Path) -> list[OCRCue]:
    """The cues' text of an SRT this module wrote (times are not needed to judge it)."""
    text = path.read_text(encoding="utf-8", errors="ignore")
    cues: list[OCRCue] = []
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n")):
        lines = [line for line in block.split("\n") if line.strip()]
        timing = next((index for index, line in enumerate(lines) if " --> " in line), None)
        if timing is not None:
            cues.append(OCRCue(0.0, 0.0, "\n".join(lines[timing + 1 :])))
    return cues


def evaluate_ocr_quality(cues: list[OCRCue], display_count: int) -> dict[str, object]:
    texts = [cue.text.strip() for cue in cues if cue.text.strip()]
    joined = "".join(texts)
    meaningful = [ch for ch in joined if not ch.isspace() and not re.match(r"[\W_]", ch)]
    japanese = [ch for ch in joined if ("\u3040" <= ch <= "\u30ff") or ("\u3400" <= ch <= "\u9fff")]
    japanese_ratio = len(japanese) / max(1, len(meaningful))
    duplicate_ratio = 1.0 - len(set(texts)) / max(1, len(texts))
    recognized_ratio = len(cues) / max(1, int(display_count))
    average_length = sum(len(text.replace("\n", "")) for text in texts) / max(1, len(texts))
    warnings: list[str] = []
    if len(cues) < 8:
        warnings.append("too_few_cues")
    if japanese_ratio < 0.35:
        warnings.append("low_japanese_ratio")
    if duplicate_ratio > 0.45:
        warnings.append("too_many_duplicates")
    if recognized_ratio < 0.12:
        warnings.append("low_recognition_coverage")
    if average_length > 90:
        warnings.append("implausibly_long_lines")
    return {
        "status": "review" if warnings else "accepted",
        "accepted": not warnings,
        "warnings": warnings,
        "japanese_ratio": round(japanese_ratio, 3),
        "duplicate_ratio": round(duplicate_ratio, 3),
        "recognized_ratio": round(recognized_ratio, 3),
        "average_length": round(average_length, 1),
    }


def image_subtitle_to_srt(
    video: Path,
    cache_dir: Path,
    *,
    subtitle_path: Path | None = None,
    embedded_stream_index: int | None = None,
    embedded_codec: str | None = None,
    ffmpeg_path: str = "ffmpeg",
    ffprobe_path: str | None = None,
    force: bool = False,
) -> tuple[Path | None, dict[str, object]]:
    """Convert Japanese PGS/SUP subtitles to SRT with Apple Vision OCR.

    This function is intentionally called during subtitle preparation, not
    during playback. Text subtitles continue to win before this fallback runs.
    """
    if subtitle_path is None and embedded_stream_index is None:
        return None, {"reason": "no_image_subtitle"}
    source_identity = (
        f"file:{subtitle_path.resolve()}:{subtitle_path.stat().st_mtime_ns}:{subtitle_path.stat().st_size}"
        if subtitle_path is not None
        else f"embedded:{video.resolve()}:{video.stat().st_mtime_ns}:{video.stat().st_size}:{embedded_stream_index}"
    )
    # Include OCR post-processing generation so improvements such as ruby/
    # furigana filtering rebuild old cached OCR text instead of silently
    # reusing the previous malformed SRT.
    digest = hashlib.sha256(f"ocr-ruby-v2:{source_identity}".encode("utf-8")).hexdigest()
    output = cache_dir / "ocr" / f"{digest}.srt"
    quality_file = output.with_suffix(".quality.json")
    if output.is_file() and output.stat().st_size > 0 and not force:
        # The quality found when it was read: an SRT rejected then (an English track, say) was
        # accepted from the cache on the next play. One from before the file is "review".
        try:
            cached_quality = json.loads(quality_file.read_text(encoding="utf-8"))
            if not isinstance(cached_quality, dict):
                raise ValueError("quality")
        except (OSError, ValueError):
            # Read before the quality was kept: judged again from its own text.
            cached_quality = evaluate_ocr_quality(_srt_cues(output), 0)
            cached_quality["recognized_ratio"] = None
            warnings = [w for w in cached_quality["warnings"] if w != "low_recognition_coverage"]
            cached_quality.update(
                warnings=warnings, accepted=not warnings, status="review" if warnings else "accepted"
            )
        return output, {
            "reason": "cached",
            "cue_count": output.read_text(encoding="utf-8", errors="ignore").count(" --> "),
            "quality": cached_quality,
        }

    if subtitle_path is not None:
        source = subtitle_path.resolve()
        if source.suffix.casefold() not in {".sup", ".pgs"}:
            return None, {"reason": "unsupported_bitmap_format", "format": source.suffix.casefold()}
    else:
        normalized_codec = str(embedded_codec or "").casefold()
        if normalized_codec and normalized_codec not in {
            "hdmv_pgs_subtitle",
            "pgs",
            "pgssub",
        }:
            return None, {
                "reason": "unsupported_bitmap_codec",
                "codec": normalized_codec,
            }
        source = cache_dir / "ocr" / f"{digest}.sup"
        # The extracted track is never reused (extraction always runs again):
        # delete it whatever the OCR outcome.
        try:
            duration = _media_duration_seconds(video, ffprobe_path or _default_ffprobe(ffmpeg_path))
            extract_embedded_pgs(
                video,
                int(embedded_stream_index),
                source,
                ffmpeg_path=ffmpeg_path,
                timeout_seconds=pgs_extract_timeout_seconds(duration),
            )
            return _ocr_bitmap_source(video, source, output)
        finally:
            source.unlink(missing_ok=True)
    return _ocr_bitmap_source(video, source, output)


def _ocr_bitmap_source(video: Path, source: Path, output: Path) -> tuple[Path | None, dict[str, object]]:
    cues: list[OCRCue] = []
    recognized = 0
    display_count = 0
    recognition_cache: dict[str, str] = {}
    started_at = time.monotonic()
    pending_start: float | None = None
    pending_image: Image.Image | None = None

    def consume(start: float, end: float, image: Image.Image | None) -> None:
        nonlocal recognized
        if image is None:
            return
        try:
            image_key = hashlib.sha256(
                f"{image.width}x{image.height}:".encode("ascii") + image.tobytes()
            ).hexdigest()
            if image_key not in recognition_cache:
                recognition_cache[image_key] = _normalize_ocr_text(_vision_recognize(image))
            text = recognition_cache[image_key]
            if not text:
                return
            recognized += 1
            if cues and cues[-1].text == text and start - cues[-1].end <= 0.25:
                previous = cues[-1]
                cues[-1] = OCRCue(start=previous.start, end=end, text=previous.text)
            else:
                cues.append(OCRCue(start=start, end=end, text=text))
        finally:
            image.close()

    try:
        for start, image in iter_pgs_compositions(source):
            display_count += 1
            if pending_start is not None:
                consume(pending_start, max(pending_start + 0.08, start), pending_image)
                pending_image = None
            pending_start = start
            pending_image = image
            if display_count % 250 == 0:
                logger.info(
                    "PROGRESS step=subtitle.ocr video=%s displays=%s cues=%s unique_images=%s elapsed_s=%.1f",
                    video.name,
                    display_count,
                    len(cues),
                    len(recognition_cache),
                    time.monotonic() - started_at,
                )
                gc.collect()
        if pending_start is not None:
            consume(pending_start, pending_start + 4.0, pending_image)
            pending_image = None
    finally:
        if pending_image is not None:
            pending_image.close()

    if not cues:
        return None, {
            "reason": "ocr_no_text",
            "display_count": display_count,
            "recognized_count": recognized,
        }
    quality = evaluate_ocr_quality(cues, display_count)
    write_exact_srt([(cue.start, cue.end, cue.text) for cue in cues], output)
    quality_file = output.with_suffix(".quality.json")
    try:
        atomic_write_json(quality_file, quality)
    except (OSError, TypeError, ValueError):
        quality_file.unlink(missing_ok=True)
    logger.info(
        "RESULT step=subtitle.ocr video=%s source=%s cues=%s displays=%s output=%s",
        video.name,
        source,
        len(cues),
        display_count,
        output,
    )
    return output, {
        "reason": "ocr_ready",
        "cue_count": len(cues),
        "display_count": display_count,
        "recognized_count": recognized,
        "quality": quality,
    }
