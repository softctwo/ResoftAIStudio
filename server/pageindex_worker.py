"""One read of a PDF, in a disposable Python process. No database access or LLM calls."""

from __future__ import annotations
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys


def offline(event, args):
    if event in (
        "socket.connect",
        "socket.getaddrinfo",
        "socket.bind",
        "subprocess.Popen",
        "os.system",
        "os.exec",
        "os.fork",
        "os.posix_spawn",
    ):
        raise PermissionError("offline document reader")


def process(data):
    import pypdfium2 as pdfium
    from pageindex.flash.api import flash_rejection_reason, page_index_flash
    from pageindex.flash import parser_pdfium_parallel

    # The pinned adapter runs many short independent requests, never one process pool per upload.
    parser_pdfium_parallel._usable_cpus = lambda: 1
    pages = []
    length = 0
    pdf = pdfium.PdfDocument(io.BytesIO(data))
    try:
        if not 1 <= len(pdf) <= 1000:
            return dict(error="PDF 请按 1 至 1000 页分册")
        for page in pdf:
            try:
                reader = page.get_textpage()
                try:
                    if reader.count_chars() > 120000:
                        return dict(error="PDF 单页内容过长，请拆分")
                    text = reader.get_text_bounded().replace("\r\n", "\n").replace("\r", "\n").strip()
                finally:
                    reader.close()
            finally:
                page.close()
            length += len(text)
            if length > 2000000:
                return dict(error="PDF 文本超过 200 万字，请按章节分册")
            pages.append(text)
    finally:
        pdf.close()
    try:
        result = page_index_flash(io.BytesIO(data), summary=False, optimize=False)
        accepted = not flash_rejection_reason(result)
        source = result.get("toc_source", "unknown")
        tree = result.get("structure", []) if accepted else []
    except Exception:
        source = "unavailable"
        tree = []
    return dict(pages=pages, tree=tree, source=source)


def main():
    sys.path.insert(0, str(Path.cwd() / "deps"))
    sys.addaudithook(offline)
    if sys.platform != "win32":
        import resource

        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        resource.setrlimit(resource.RLIMIT_CPU, (110, 110))
        if sys.platform.startswith("linux"):
            resource.setrlimit(resource.RLIMIT_AS, (2100 << 20, 2100 << 20))
    data = sys.stdin.buffer.read((16 << 20) + 1)
    if not data.startswith(b"%PDF-") or len(data) > 16 << 20:
        raise ValueError("invalid pdf")
    with redirect_stdout(io.StringIO()):
        info = process(data)
    sys.stdout.buffer.write(json.dumps(info, ensure_ascii=False).encode())


if __name__ == "__main__":
    main()
