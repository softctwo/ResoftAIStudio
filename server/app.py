"""RegPilot HTTP service. One single-tenant sandbox per trusted implementation team."""

from __future__ import annotations
import argparse
import hmac
import json
import mimetypes
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from . import deploy, issue_scope, logbook, runtime, access, team, volume_limits

DIST = runtime.ROOT / "dist"


def write_stdout(message):
    """按标准输出编码写出一行。无法编码时改用替换字符，避免启动提示中断服务。"""
    try:
        print(message, flush=True)
    except UnicodeEncodeError:
        stream = sys.stdout
        encoding = getattr(stream, "encoding", None) or "utf-8"
        data = (message + "\n").encode(encoding, "replace")
        buffer = getattr(stream, "buffer", None)
        if buffer is not None:
            buffer.write(data)
            stream.flush()
        else:
            stream.write(data.decode(encoding, "replace"))
            stream.flush()


MAX_BODY = 6_000_000
# Do not inherit platform registry associations for browser modules.
STATIC_TYPES = {
    ".js": "text/javascript",
    ".txt": "text/plain; charset=utf-8",
    ".css": "text/css",
    ".html": "text/html",
    ".wasm": "application/wasm",
    ".svg": "image/svg+xml",
}


class Handler(BaseHTTPRequestHandler):
    person = None
    cookie_header = ""
    event = None
    status = 0

    def send(self, body, code=200, mime="application/json; charset=utf-8"):
        from .handover import Download

        self.status = code
        if isinstance(body, Download):
            with body.stream:
                self.send_response(code)
                self.send_header("Content-Type", body.mime)
                self.send_header("Content-Length", str(body.size))
                self.send_header("Content-Disposition", f'attachment; filename="{body.filename}"')
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                shutil.copyfileobj(body.stream, self.wfile, 256 * 1024)
                return
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if self.cookie_header:
            self.send_header("Set-Cookie", self.cookie_header)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; frame-ancestors 'none'; frame-src 'self' blob:; "
            f"script-src 'self' '{deploy.PREVIEW_HASH}'; "
            "font-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
            "media-src 'self' blob:; object-src 'none'; base-uri 'none'",
        )
        self.end_headers()
        self.wfile.write(body)

    def allowed(self):
        service = self.server.workbench
        if service.team_enabled:
            if not access.origin_allowed(self.headers):
                return False
            self.person = team.authenticate(service, self.headers)
            return self.person is not None
        host = self.headers.get("Host", "")
        token = self.server.token
        if token:
            return hmac.compare_digest(
                self.headers.get("Authorization", "").encode(), b"Bearer " + token.encode()
            )
        if not access.is_local(host):
            return False
        origin = self.headers.get("Origin")
        return not origin or origin == "http://" + host

    def session(self, service):
        if (
            self.command != "POST"
            or not service.team_enabled
            or not access.origin_allowed(self.headers, True)
        ):
            raise team.Denied("仅支持从团队沙箱同源页面登录")
        size = int(self.headers.get("Content-Length", 0))
        if not 0 < size <= 4096 or self.headers.get_content_type() != "application/json":
            raise ValueError("登录请求无效")
        body = json.loads(self.rfile.read(size))
        if not isinstance(body, dict):
            raise ValueError("登录请求无效")
        if body.get("op") == "logout":
            team.logout(service, team.authenticate(service, self.headers))
            value = ""
        elif body.get("op") == "login":
            value = team.login(service, body.get("token"))
        else:
            raise ValueError("登录动作无效")
        self.cookie_header = team.cookie_value(value, self.headers["Origin"].startswith("https://"))
        return self.send(dict(ok=True))

    def api(self, path, query):
        from .workbench import templates, local_model, plan

        from . import operations

        service = self.server.workbench
        if self.command == "GET":
            asked = query.get("project", [])
            project = asked[0] if len(asked) == 1 else ""
            if path == "/api/health":
                return dict(ok=True)
            if self.person and path not in ("/api/state", "/api/reference-context"):
                if path not in access.READS:
                    raise team.Denied("该接口未配置授权")
                if len(asked) != 1 or not project:
                    raise ValueError("请指定实施项目")
                self.person.require(project, "read")
            if path == "/api/preview":
                if len(asked) != 1 or project not in {p["id"] for p in service.projects()}:
                    raise ValueError("请指定有效的实施项目")
                return deploy.preview(service.root / project)
            if path in ("/api/catalog", "/api/inventory", "/api/cases", "/api/task", "/api/tasks"):
                if len(asked) != 1 or not project:
                    raise ValueError("请指定实施项目")
            if path == "/api/catalog":
                from . import catalog

                return catalog.handle(service, project)
            if path == "/api/inventory":
                return operations.inventory(service, project)
            if path == "/api/cases":
                return operations.overview(service, project)
            if path in ("/api/state", "/api/reference-context"):
                projects = service.projects()
                if self.person and not self.person.admin:
                    projects = [p for p in projects if p["id"] in self.person.grants]
                if not projects:
                    raise team.Denied("当前账号暂未分配项目，请联系团队管理员")
                if (
                    path == "/api/reference-context"
                    and "project" in query
                    and (len(asked) != 1 or project not in {p["id"] for p in projects})
                ):
                    raise team.Denied("此知识库项目不可用，请选择有权访问的项目")
                if "project" in query and (len(asked) != 1 or not project):
                    raise ValueError("请指定实施项目")
                if project and project not in {p["id"] for p in projects}:
                    project = projects[0]["id"]
                if not project:
                    session = self.person.catalog() if self.person else dict(team=False)
                    context = dict(
                        project="",
                        projects=projects,
                        session=session,
                        model=local_model.status(),
                    )
                    if path == "/api/reference-context":
                        return context | dict(model=dict(available=bool(context["model"]["available"])))
                    return dict(
                        **context,
                        tasks=[],
                        cases=[],
                        caseStats=dict(total=0, closed=0, high=0, product=0),
                        batchStats=dict(total=0, running=0, signed=0),
                        templates=templates(""),
                        volume=volume_limits.snapshot(),
                    )
                context = dict(
                    project=project,
                    projects=projects,
                    session=self.person.public(project) if self.person else dict(team=False),
                    model=local_model.status(),
                )
                if path == "/api/reference-context":
                    return context | dict(model=dict(available=bool(context["model"]["available"])))
                return dict(
                    **context,
                    tasks=service.tasks(project),
                    **operations.overview(service, project),
                    templates=templates(project),
                    volume=volume_limits.snapshot(),
                )
            if path == "/api/task":
                from . import releases

                return releases.safe_task(service.task(query.get("id", [""])[0], project), self.person)
            if path == "/api/tasks":
                return service.tasks(project)
        elif self.command == "POST":
            size = int(self.headers.get("Content-Length", 0))
            if path == "/api/batches/upload":
                from . import materials

                self.event = access.guard(
                    service, self.person, path, dict(project=query.get("project", [""])[0])
                )
                if self.headers.get_content_type() != "application/octet-stream":
                    raise ValueError("请通过文件上传入口提交材料")
                return materials.store(
                    service, query.get("project", [""])[0], query.get("name", [""])[0], size, self.rfile
                )
            limit = (
                32_000_000
                if path
                in {
                    "/api/mapping/read",
                    "/api/mapping/combine",
                    "/api/mapping/matrix",
                    "/api/mapping/matrixSheet",
                    "/api/mapping/matrixAdd",
                    "/api/mapping/save",
                    "/api/mapping/export",
                    "/api/meetings",
                    "/api/references",
                    "/api/rulebooks",
                    "/api/ledgers",
                    "/api/deltas",
                    "/api/dossiers",
                    "/api/interviews",
                    "/api/standards",
                    "/api/regime",
                    "/api/releases",
                    "/api/models",
                }
                else MAX_BODY
            )
            if not 0 < size <= limit or self.headers.get_content_type() != "application/json":
                raise ValueError(f"请提交 {limit // 1_000_000} MB 以内的 JSON 请求")
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                raise ValueError("无效的任务请求")
            self.event = access.guard(service, self.person, path, body)
            if path == "/api/references":
                from . import atlas

                return atlas.handle(service, body, self.person)
            if path == "/api/requirements":
                from . import requirements

                return requirements.handle(service, body, self.person)
            if path == "/api/intake":
                from . import intake

                return intake.handle(service, body)
            if path == "/api/diagnosis":
                from . import diagnosis

                return diagnosis.handle(service, body, self.person)
            if path == "/api/issues":
                from . import issues

                return issues.handle(service, body, self.person)
            if path == "/api/customer":
                from . import customer

                return customer.handle(service, body)
            if path == "/api/releases":
                from . import releases

                return releases.handle(service, body, self.person)
            if path == "/api/cross":
                from . import cross

                return cross.handle(service, body, self.person)
            if path == "/api/wire-spec":
                from . import wire_desk

                return wire_desk.handle(service, body, self.person)
            if path == "/api/mart":
                from . import mart

                return mart.handle(service, body, self.person)
            if path == "/api/quality":
                from . import quality

                return quality.handle(service, body, self.person)
            if path == "/api/extract":
                from . import extracts

                return extracts.handle(service, body, self.person)
            if path == "/api/worklist":
                from . import worklist

                return worklist.handle(service, body, self.person)
            if path == "/api/team":
                return team.manage(service, self.person, body)
            if path == "/api/collaboration":
                from . import collaboration

                return collaboration.handle(service, body, self.person)
            if path == "/api/batches":
                from . import batches

                return batches.handle(service, body)
            if path == "/api/batches/export":
                from . import handover

                return handover.build(service, body)
            if path.startswith("/api/mapping/"):
                from .mapping_store import handle

                return handle(service, path.removeprefix("/api/mapping/"), body, self.person)
            if path == "/api/convert":
                from .office import convert

                return dict(text=convert(body.get("name"), body.get("encoded")))
            if path == "/api/cases":
                return operations.record(service, body, self.person)
            if path == "/api/case-detail":
                from .workbench import checked

                with service.db() as db:
                    ticket = db.execute(
                        "SELECT * FROM cases WHERE project=? AND id=?",
                        (checked(body.get("project"), 50), checked(body.get("id"), 50)),
                    ).fetchone()
                    if not ticket:
                        raise ValueError("来源问题不存在")
                    item = operations._items(db, [ticket])[0]
                    project = checked(body.get("project"), 50)
                    retest = checked(body.get("retest", item.get("retest", "")), 50) or (
                        (item.get("batchRun") or {}).get("id") or ""
                    )
                    origin = issue_scope.origin_of(db, item["id"], item)
                    if origin and retest:
                        item["scopeCompare"] = issue_scope.compare(
                            issue_scope.snapshot(db, project, origin),
                            issue_scope.snapshot(db, project, retest),
                        )
                    return item
            if path == "/api/case-list":
                return operations.case_list(service, body)
            if path == "/api/assistant":
                from . import assistant

                return assistant.handle(service, body, self.person)
            if path == "/api/reruns":
                from . import reruns

                return reruns.handle(service, body, self.person)
            if path == "/api/schedule":
                from . import schedule

                return schedule.handle(service, body, self.person)
            if path == "/api/dossiers":
                from . import dossiers

                return dossiers.handle(service, body, self.person)
            if path == "/api/standards":
                from . import standards

                return standards.handle(service, body, self.person)
            if path == "/api/regime":
                from . import regime

                return regime.handle(service, body, self.person)
            if path == "/api/ledgers":
                from . import ledgers

                return ledgers.handle(service, body, self.person)
            if path == "/api/deltas":
                from . import deltas

                return deltas.handle(service, body, self.person)
            if path == "/api/rulebooks":
                from . import rulebooks

                return rulebooks.handle(service, body, self.person)
            if path == "/api/meetings":
                from . import meetings

                return meetings.handle(service, body, self.person)
            if path == "/api/interviews":
                from . import interviews

                return interviews.handle(service, body, self.person)
            if path == "/api/models":
                from . import model_hub

                return model_hub.handle(body, self.person)
            if path == "/api/library":
                from . import library_exchange

                return library_exchange.handle(service, body, self.person)
            if path == "/api/knowledge":
                from . import knowledge

                return knowledge.handle(service, body)
            if path == "/api/projects":
                return service.new_project(body.get("name"))
            if path == "/api/plan":
                return plan(body)
            if path == "/api/run":
                return dict(ids=service.submit(body, member=self.person.id if self.person else None))
            if path in ("/api/review", "/api/confirm"):
                key, project = body.get("id"), body.get("project")
                if not isinstance(key, str) or not isinstance(project, str):
                    raise ValueError("请指定项目与任务")
                if path == "/api/review":
                    service.review(key, project, self.person)
                else:
                    service.confirm(key, project, body.get("previewId"), person=self.person, details=body)
                return dict(ok=True)
        raise ValueError("接口不存在")

    def handle_request(self):
        started = time.monotonic()
        self.status = 0
        try:
            self.respond()
        finally:
            path = self.path.split("?", 1)[0]
            if path.startswith("/api/"):
                logbook.access(
                    self.command,
                    path,
                    self.status,
                    time.monotonic() - started,
                    self.person.id if self.person else "",
                )

    def respond(self):
        self.event, self.person, self.cookie_header = None, None, ""
        service = self.server.workbench
        try:
            url = urlsplit(self.path)
            if url.path.startswith("/api/"):
                if not service.team_enabled:
                    with service.db() as db:
                        service.team_enabled = team.enabled(db)
                if url.path == "/api/session":
                    return self.session(service)
                if not self.allowed():
                    if service.team_enabled:
                        return self.send({"error": "请使用团队成员凭证登录", "login": True}, 401)
                    return self.send({"error": "沙箱授权失败，请检查连接配置"}, 403)
                result = self.api(url.path, parse_qs(url.query))
                access.record(service, self.person, self.event, result)
                return self.send(result)
            file = (DIST / (url.path.strip("/") or "index.html")).resolve()
            if not file.is_relative_to(DIST) or not file.is_file() or self.command != "GET":
                return self.send({"error": "文件不存在"}, 404)
            return self.send(
                file.read_bytes(),
                mime=STATIC_TYPES.get(file.suffix.lower())
                or mimetypes.guess_type(file.name)[0]
                or "application/octet-stream",
            )
        except (BrokenPipeError, ConnectionResetError):
            pass
        except team.Denied as exc:
            if self.person:
                access.record(service, self.person, ("", "授权拦截", ""), outcome="拒绝")
            self.send({"error": str(exc)}, 403)
        except (json.JSONDecodeError, UnicodeError, RecursionError):
            self.send({"error": "输入内容编码或格式错误"}, 400)
        except ValueError as exc:
            access.record(service, self.person, self.event, outcome="未通过")
            self.send({"error": str(exc)}, 400)
        except Exception as exc:
            message = logbook.explain(exc, "服务器执行异常，请核对参数并重试", "HTTP 请求")
            self.send({"error": message}, 500)

    do_GET = do_POST = handle_request

    def log_message(self, *args):
        pass


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--parent-pipe", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    os.umask(0o077)
    token = os.getenv("RESOFT_TOKEN", "")
    directory = os.getenv("RESOFT_DATA_DIR", runtime.ROOT / ".data/sandbox")
    if args.host not in ("localhost", "127.0.0.1") and len(token) < 24 and not team.configured(directory):
        parser.error("外部服务需启用团队访问或设置不少于 24 位的 RESOFT_TOKEN，并通过 HTTPS 网关访问")
    from .workbench import Workbench

    with ThreadingHTTPServer((args.host, args.port), Handler) as server:
        server.token = token
        server.workbench = Workbench(directory)
        journal = logbook.start(directory)
        proc = runtime.start()

        def stop(*_):
            raise KeyboardInterrupt

        signal.signal(signal.SIGTERM, stop)
        try:
            write_stdout(f"RESOFT_READY {server.server_port}")
            write_stdout(f"http://{args.host}:{server.server_port}")
            if (
                args.host in ("localhost", "127.0.0.1")
                and not token
                and not team.configured(directory)
            ):
                write_stdout(
                    "本机回环且未配置团队或令牌：本机进程可以调用 API。团队试点请先按 docs/team.md 初始化。"
                )
            if args.parent_pipe:

                def watch_parent():
                    try:
                        os.read(sys.stdin.fileno(), 1)
                    finally:
                        server.shutdown()

                threading.Thread(target=watch_parent, daemon=True).start()
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            if proc is not None and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
            server.workbench.workers.shutdown(wait=True)
            logbook.stop(journal)


if __name__ == "__main__":
    main()
