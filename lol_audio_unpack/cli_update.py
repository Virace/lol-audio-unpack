"""命令行主动检查更新只返回本次核实的结果，不展示或改变其他渠道的提醒。"""

from .app import preferences
from .cli_version import version
from .messages import error, error_fields
from .updates import check, service


def execute(channel=None):
    """等待手动检查完成，保留更新状态和适用于此安装的下载记录。"""
    installation = check.installed()
    result = {
        "status": "failed",
        "version": installation.version if installation else version(),
        "channel": channel,
        "result": "failed",
        "release": None,
        "asset": None,
        "downgrade": False,
    }
    if installation is None:
        return {**result, **error_fields(error("lau_update_unavailable"))}
    updates = service.Updates(installation)
    try:
        status = updates.check(channel)
    except (OSError, ValueError) as exc:
        selected = getattr(exc, "update_channel", None) or channel
        if not selected:
            # 更新记录库无法打开时还没读过设置。单查渠道，不再访问被占用的检查记录。
            try:
                prefs = preferences.read_keys({"update.channel"})
                selected = prefs.values["update.channel"] or installation.channel
            except OSError, ValueError:
                pass
        result["channel"] = selected
        return {**result, **error_fields(exc)}
    result.update(channel=status["channel"], platform=status["platform"])
    if status["error"]:
        return {**result, **status["error"], "result": status["result"]}
    if status["phase"] != "idle" or status["result"] not in (
        "available",
        "up_to_date",
        "no_match",
    ):
        return {**result, **error_fields(error("lau_update_failed"))}
    result.update(
        status="ok",
        result=status["result"],
        release=status["release"],
        asset=status["asset"],
        downgrade=bool(status["release"] and updates.downgrade(status["release"])),
    )
    return result
