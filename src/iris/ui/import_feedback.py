"""Summarize file transfers separately from folder membership changes."""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from iris.domain.assets import Asset
from iris.domain.trash import PurgeRecovery
from iris.services import ImportResult


@dataclass(frozen=True, slots=True)
class ImportFeedback:
    message: str
    details: str
    retry: tuple[Asset, ...]


_REASONS = {
    "invalid_source": "无效的来源文件", "invalid_image": "格式不支持或图片损坏",
    "library_busy": "素材库正忙，请稍后重试", "copy_failed": "复制失败，请检查磁盘空间和权限",
    "source_changed": "源文件已变更", "target_conflict": "已有原图与记录冲突",
    "library_error": "无法核验或写入素材，请检查原图和归类是否已变更",
    "in_trash": "相同素材已在回收站，请先恢复",
    "recovery_pending": "请在排除文件占用后重新打开素材库",
    "missing_payload": "未找到暂存文件或原图", "staged_mismatch": "暂存文件校验失败",
    "folder_missing": "目标文件夹已失效，请重新选择",
    "assignment_failed": "归类失败，请检查素材库后重试",
}


def describe_import(
    items: Sequence[ImportResult], *, targeted: bool = False, recovery: bool = False,
    cancelled: bool = False, purges: PurgeRecovery = PurgeRecovery(),
) -> ImportFeedback:
    counts = Counter(item.status for item in items)
    parts = ["已取消"] if cancelled else []
    if purges.finished:
        parts.append(f"已补完永久删除 {purges.finished} 张")
    if purges.retained:
        parts.append(f"删除中断，已保留在回收站 {purges.retained} 张")
    assignments = Counter(item.assignment for item in items)
    if targeted and items:
        reused = sum(item.status == "duplicate" and item.assignment == "added" for item in items)
        parts.extend((
            f"新导入 {counts['imported']}", f"复用 {reused}", f"已归类 {assignments['existing']}",
            f"失败 {counts['failed'] + counts['in_progress'] + assignments['unassigned']}",
        ))
    else:
        labels = {"imported": "已导入", "duplicate": "重复", "in_progress": "待处理",
                  "failed": "失败", "recovered": "已恢复"}
        parts.extend(f"{title} {counts[key]}" for key, title in labels.items() if counts[key])
    if counts["restored"]:
        parts.append(f"从回收站恢复 {counts['restored']}")
    if counts["skipped"]:
        parts.append(f"已跳过 {counts['skipped']}")
    retry = {}
    lines = []
    for item in items:
        if item.credit == "saved":
            parts.append("已保存来源")
        elif item.credit == "preserved":
            parts.append("已保留原有来源")
        elif item.credit == "failed":
            parts.append("来源未保存，请在详情中补充")
        if item.assignment == "unassigned" and item.operation:
            asset = item.operation.asset
            retry[asset.id] = asset
            lines.append(f"{asset.image.name}    已入库，未加入目标文件夹。{_REASONS.get(item.error, '')}")
        elif item.status == "failed" or (targeted and item.status == "in_progress"):
            name = item.source.name if item.source else item.operation.asset.image.name
            reason = _REASONS.get(item.error, "导入失败，请检查素材库")
            if item.status == "in_progress":
                reason = "已有导入任务，请在任务完成后重试归类"
            lines.append(f"{name}    {reason}")
        elif item.assignment in ("existing", "added") and item.operation:
            retry.pop(item.operation.asset.id, None)
    if retry:
        parts.append(f"待归类 {len(retry)}")
    message = "    ".join(parts) if parts else ("" if recovery else "未找到可导入的文件")
    return ImportFeedback(message, "\n".join(lines), tuple(retry.values()))
