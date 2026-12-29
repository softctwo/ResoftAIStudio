"""测试里为客户项目关闭正式问题启用团队模式。作者：张彦龙"""

from __future__ import annotations

from . import team


def enable_team(service):
    with service.db() as db:
        if team.enabled(db):
            return
    team.bootstrap(service.root, "关闭管理员")
