"""Small, standard-library parser for bounded in-memory document uploads."""
from __future__ import annotations

import io
from pathlib import Path
import re
import xml.etree.ElementTree as ET
import zipfile
import zlib

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_DOCX_XML_BYTES = 10 * 1024 * 1024


def extract_text_from_binary_upload(filename: str, raw_bytes: bytes) -> str:
    """Extract bounded text from DOCX, PDF, and supported plain-text uploads."""
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        raise ValueError(f"uploaded file exceeds maximum allowed size ({MAX_UPLOAD_BYTES} bytes)")
    ext = Path(filename or "").suffix.lower()
    if ext not in {".docx", ".pdf", ".txt", ".md", ".csv", ".json", ".py", ".js", ".html", ".log"}:
        raise ValueError("unsupported uploaded file type")
    if ext == ".docx":
        try:
            with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
                info = zf.getinfo("word/document.xml")
                total_size = sum(member.file_size for member in zf.infolist())
                if len(zf.infolist()) > 1000 or total_size > MAX_DOCX_XML_BYTES * 2:
                    raise ValueError("decompressed .docx archive exceeds safety limits")
                if info.file_size > MAX_DOCX_XML_BYTES or (info.compress_size == 0 and info.file_size > 0):
                    raise ValueError("decompressed .docx content exceeds safety limit")
                if info.compress_size and info.file_size / info.compress_size > 200:
                    raise ValueError(".docx compression ratio exceeds safety limit")
                xml_bytes = zf.read("word/document.xml")
                if len(xml_bytes) > MAX_DOCX_XML_BYTES:
                    raise ValueError("decompressed .docx content exceeds safety limit")
            root = ET.fromstring(xml_bytes)
            texts = [element.text for element in root.iter() if element.tag.endswith("}t") and element.text]
            return " ".join(texts).strip()
        except Exception as exc:
            raise ValueError(f"failed to parse .docx file: {exc}") from exc

    if ext == ".pdf":
        if not raw_bytes.startswith(b"%PDF-"):
            raise ValueError("uploaded content is not a PDF file")
        extracted_parts: list[str] = []
        extracted_bytes = 0
        for match in re.finditer(rb"stream[\r\n]+([\s\S]*?)[\r\n]+endstream", raw_bytes):
            try:
                decoder = zlib.decompressobj()
                decomp = decoder.decompress(match.group(1), MAX_DOCX_XML_BYTES + 1)
                if len(decomp) > MAX_DOCX_XML_BYTES or decoder.unconsumed_tail:
                    raise ValueError("PDF stream exceeds extraction safety limit")
            except ValueError:
                raise
            except Exception:
                decomp = match.group(1)
            for text_match in re.finditer(rb"\(([^()\\]{2,250})\)", decomp):
                piece = text_match.group(1).decode("utf-8", errors="ignore").strip()
                if piece and any(char.isalnum() for char in piece):
                    extracted_bytes += len(piece.encode("utf-8"))
                    if extracted_bytes > MAX_UPLOAD_BYTES * 2:
                        raise ValueError("PDF extracted text exceeds safety limit")
                    extracted_parts.append(piece)
            if extracted_bytes > MAX_UPLOAD_BYTES * 2:
                break
        if not extracted_parts:
            for text_match in re.finditer(rb"\(([^()\\]{3,250})\)", raw_bytes):
                piece = text_match.group(1).decode("utf-8", errors="ignore").strip()
                if piece and any(char.isalnum() for char in piece):
                    extracted_bytes += len(piece.encode("utf-8"))
                    if extracted_bytes > MAX_UPLOAD_BYTES * 2:
                        raise ValueError("PDF extracted text exceeds safety limit")
                    extracted_parts.append(piece)
        return " ".join(extracted_parts).strip() or raw_bytes.decode("utf-8", errors="ignore").strip()

    if b"\x00" in raw_bytes:
        raise ValueError("text upload contains binary data")
    try:
        return raw_bytes.decode("utf-8", errors="strict").strip()
    except UnicodeDecodeError as exc:
        raise ValueError("text upload must be valid UTF-8") from exc
