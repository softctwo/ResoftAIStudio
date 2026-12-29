"""Generate a non-operational handoff kit and a bounded review checklist for one release."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from . import deploy, handover, local_model

MANUAL = """# 项目接入包

本包仅供项目和系统管理员核对，未读取本机现有配置、密钥、制品或客户数据。模板中的项目编号来自当前项目。
示例主机不可访问，摘要是占位值。所有配置都需要管理员在受控环境独立核准并安装。本包不会自动连接或修改任何主机。

## 服务端沙箱

1. 使用批准的构建产物，独立核验 JAR 的 SHA-256。把 sandbox.example.json 中的目标别名、主机、账号、路径、端口和版本清单替换为本项目已批准的值。项目 ID 保持不变。一个版本只对应一个内容摘要。
2. 配置文件、制品和主机指纹文件均用无空格的绝对路径，不能使用符号链接，不能允许其他用户写入。核验主机公钥后登记到专用 known_hosts。私钥仅对服务账号可读，权限 0600。也可以移除 identityFile 并使用服务账号已有的 SSH agent。
3. 通过 RESOFT_DEPLOY_CONFIG 指定正式配置，重启服务后在「应用部署」检查环境。客户项目默认要求验证证据；仅当明确写入 `"requireProof": false` 时才允许不附测试材料。选择项目中已通过的验证任务或零差异、已签收的核对批次。
4. 先在受控测试环境验证。预检只访问本地登记文件。人工确认会连接目标主机、切换版本并重启服务。请先核实变更窗口、备份及恢复方式。

## Linux 目标机

1. 使用专用非 root 账号、用户级 systemd、适配的 Java 环境和 Python 3.10+。安装接收端到 /usr/local/libexec/resoft-release.py，目标机确认其完整性后由管理员持有，部署账号不可修改。
2. 管理员单独确认允许的版本及 SHA-256，按 receiver.example.json 在 /etc/resoft-release.json 登记。部署账号仅可读。
3. 由管理员在该账号的授权公钥条目上设置受限命令选项，后接已批准的公钥。

    restrict,command="/usr/bin/python3 /usr/local/libexec/resoft-release.py --forced"

4. 核实用户级 resoft.service 模板的运行目录、Java 参数、监听端口并由管理员加载。应用需通过回环地址的 GET /actuator/health 返回 HTTP 200 和 {"status":"UP"}。接收器维护专属目录 ~/.resoft-release 与 current.jar，禁止把旧系统的手工文件指向该路径。
5. 先演练健康失败与回退，验收时逐项记录目标版本、制品摘要、健康回执和应用功能检查。远程结果未知时先现场核实，不自动重试。回退只涵盖制品，不涵盖数据库和外部配置。

MANIFEST.json 仅用于检查传输一致性。应通过可信渠道独立核对接收端代码和制品。
"""
UNIT = """[Unit]
Description=Regulatory reporting service

[Service]
WorkingDirectory=%h/.resoft-release
ExecStart=/usr/bin/java -Dserver.port=18080 -jar %h/.resoft-release/current.jar
Restart=on-failure
RestartSec=3

[Install]
WantedBy=default.target
"""


def kit(project):
    # Do not derive template values from inventory or accept paths from the client.
    data = io.BytesIO()
    target = dict(
        project=project,
        host="uat.example.invalid",
        port=22,
        user="regreport",
        knownHosts="/etc/resoft/known_hosts",
        identityFile="/etc/resoft/keys/uat",
        requireProof=True,
        artifacts={"1.0.0": dict(file="/srv/resoft/builds/1.0.0/app.jar", sha256="0" * 64)},
    )
    with zipfile.ZipFile(data, "w", compression=zipfile.ZIP_DEFLATED) as z:
        archive = handover.Package(z)
        archive.data("README.md", MANUAL.encode())
        archive.json("sandbox.example.json", dict(targets=dict(uat=target)))
        archive.json("receiver.example.json", dict(healthPort=18080, versions={"1.0.0": "0" * 64}))
        archive.data("resoft.service.example", UNIT.encode())
        archive.data("resoft-release.py", Path(deploy.__file__).read_bytes())
        archive.json("MANIFEST.json", dict(format="regpilot.onboarding.v1", files=list(archive.manifest)))
    size = data.tell()
    data.seek(0)
    return handover.Download(data, size, "regpilot-ssh-kit.zip")


CHECKS = {
    "基线核验": "对照已批准的构建清单、目标环境和 SHA-256，确认没有替换版本或复用旧审批。",
    "应用验收": "核对实际版本、服务健康状态与业务入口，试跑一项已知结果的授权样例。",
    "恢复验证": "复查上个可用版本、恢复步骤与备份可用性，单独核实数据库和配置变更。",
    "范围复核": "确认变更范围、时间窗口、影响机构、业务停机安排和通知责任人。",
    "证据审查": "比对本次制品对应的测试版本和签收范围，确保没有新出现的阻断项。",
    "故障排查": "由环境管理员核对服务记录、在用版本和健康响应，再决定是否需要新预检。",
    "演练复盘": "核对临时文件切换顺序、健康响应和恢复结果。离线演练无法证明远程环境可用。",
}


def advise(detail, model):
    state = detail["state"]
    labels = ["基线核验", "范围复核", "恢复验证", "证据审查"]
    warning = "确认会向登记主机传输 JAR 并重启服务。需人工复核。"
    if state in ("recovered", "uncertain"):
        warning = "优先确认实际服务状态和回退结果，请勿直接重试。"
        labels = ["故障排查", "恢复验证", "应用验收"]
    elif state == "drilled":
        warning = "仅完成离线文件切换演练。"
        labels = ["演练复盘", "恢复验证", "应用验收"]
    elif state in ("verified", "released"):
        warning = "已有校验结果。业务功能和报送口径仍需项目组核实。"
        labels = ["应用验收", "基线核验", "证据审查"]
    elif state not in ("waiting", "deploying"):
        warning = "尚未获得可执行的审批，需重新核验。"
    elif state == "deploying":
        warning = "请等候执行回执，勿重复提交。"
    plan = detail["plan"]
    signals = dict(
        阶段=detail["label"],
        方式=detail["mode"],
        包含变更范围=bool(plan.get("scope")),
        包含恢复预案=bool(plan.get("fallback")),
        关联验证成果=bool(plan.get("proof")),
        存在阻断=bool(detail["holds"]),
    )
    engine = "内置顺序"
    if model:
        try:
            choice = local_model._generate(
                "你协助项目人员复核变更记录，只从给定候选中选一个优先检查方向。",
                dict(情况=signals, 候选=labels),
                {"方向": {"type": "string", "enum": labels}},
                45,
            )["方向"]
            if choice in labels:
                labels.remove(choice)
                labels.insert(0, choice)
                engine = local_model.status()["model"]
        except (ValueError, KeyError):
            engine = "模型暂不可用 · 内置顺序"
    return dict(engine=engine, warning=warning, items=[dict(label=k, note=CHECKS[k]) for k in labels])
