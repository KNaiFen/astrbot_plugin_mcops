from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .routing import (
    GROUP_MESSAGE_TYPES as GROUP_MESSAGE_TYPES,
)
from .routing import (
    MAX_GROUP_ID_LENGTH as MAX_GROUP_ID_LENGTH,
)
from .routing import (
    GroupRouteKey,
    group_route_for_lookup,
    parse_group_route,
    parse_scope_group_route,
    platform_routes_overlap,
)


class GroupSharingConfigError(ValueError):
    """群额外功能配置无效。"""


@dataclass(frozen=True)
class GroupShare:
    main_group_id: str
    child_group_ids: tuple[str, ...]
    notify_player_changes_enabled: bool = False
    notification_group_ids: tuple[str, ...] = ()
    notification_server_ids: tuple[int, ...] = ()
    platform_id: str | None = None
    message_type: str = "GroupMessage"


@dataclass(frozen=True)
class NotificationRoute:
    share: GroupShare
    platform_id: str | None

    @property
    def unified_msg_origins(self) -> tuple[str, ...]:
        if self.platform_id is None:
            return ()
        message_type = (
            self.share.message_type
            if self.share.platform_id is not None
            else "GroupMessage"
        )
        return tuple(
            f"{self.platform_id}:{message_type}:{group_id}"
            for group_id in self.share.notification_group_ids
        )


@dataclass(frozen=True)
class ScopeAccess:
    raw_scope_id: str
    data_scope_id: str
    group_id: str | None
    main_group_id: str | None = None

    @property
    def is_child(self) -> bool:
        return self.main_group_id is not None


def _normalize_group_id_list(
    value: Any, *, field: str, main_route: GroupRouteKey
) -> tuple[str, ...]:
    if not isinstance(value, list):
        raise GroupSharingConfigError(f"{field} 必须是列表")

    normalized_values: list[str] = []
    seen_values: set[str] = set()
    for index, item in enumerate(value, start=1):
        item_field = f"{field}[{index}]"
        route = parse_group_route(
            item, field=item_field, error_cls=GroupSharingConfigError
        )
        if route.is_qualified and not main_route.is_qualified:
            raise GroupSharingConfigError(f"{item_field} 请同时在主群填写完整平台路由")
        if route.is_qualified and route.platform_id != main_route.platform_id:
            raise GroupSharingConfigError(
                f"{item_field} 必须与主群使用同一平台，不能跨平台"
            )
        if route.group_id not in seen_values:
            normalized_values.append(route.group_id)
            seen_values.add(route.group_id)
    return tuple(normalized_values)


def _normalize_server_id_list(value: Any, *, field: str) -> tuple[int, ...]:
    if not isinstance(value, list):
        raise GroupSharingConfigError(f"{field} 必须是列表")

    normalized_values: list[int] = []
    seen_values: set[int] = set()
    for index, item in enumerate(value, start=1):
        item_field = f"{field}[{index}]"
        if isinstance(item, bool):
            raise GroupSharingConfigError(f"{item_field} 必须是正整数服务器 ID")
        if isinstance(item, int):
            normalized = item
        elif isinstance(item, str) and item.strip().isdigit():
            normalized = int(item.strip())
        else:
            raise GroupSharingConfigError(f"{item_field} 必须是正整数服务器 ID")
        if normalized <= 0:
            raise GroupSharingConfigError(f"{item_field} 必须是正整数服务器 ID")
        if normalized not in seen_values:
            normalized_values.append(normalized)
            seen_values.add(normalized)
    return tuple(normalized_values)


class GroupSharingResolver:
    """把 AstrBot 插件配置解析为同平台内的共享 scope 路由。"""

    def __init__(self, shares: tuple[GroupShare, ...] = ()):
        self.shares = shares
        self._share_by_main = {
            (share.platform_id, share.main_group_id): share for share in shares
        }
        self._share_by_child = {
            (share.platform_id, child_group_id): share
            for share in shares
            for child_group_id in share.child_group_ids
        }
        self._observed_child_scopes: set[str] = set()

    @classmethod
    def from_entries(cls, entries: list[dict[str, Any]]) -> GroupSharingResolver:
        shares: list[GroupShare] = []
        seen_main_groups: dict[str, set[str | None]] = {}
        child_owner: dict[str, dict[str | None, str]] = {}
        for index, raw_entry in enumerate(entries, start=1):
            entry_path = f"监控群配置[{index}]"
            if not isinstance(raw_entry, Mapping):
                raise GroupSharingConfigError(f"{entry_path} 必须是对象")

            enabled = raw_entry.get("enabled", True)
            if not isinstance(enabled, bool):
                raise GroupSharingConfigError(f"{entry_path}.enabled 必须是布尔值")
            if not enabled:
                continue

            route = parse_group_route(
                raw_entry.get("main_group_id"),
                field=f"{entry_path}.main_group_id",
                error_cls=GroupSharingConfigError,
            )
            main_group_id, platform_id = route.group_id, route.platform_id
            children = _normalize_group_id_list(
                raw_entry.get("child_group_ids", []),
                field=f"{entry_path}.child_group_ids",
                main_route=route,
            )
            notify_enabled = raw_entry.get(
                "notify_player_changes_enabled",
                False,
            )
            if not isinstance(notify_enabled, bool):
                raise GroupSharingConfigError(
                    f"{entry_path}.notify_player_changes_enabled 必须是布尔值"
                )
            notification_groups = _normalize_group_id_list(
                raw_entry.get("notification_group_ids", []),
                field=f"{entry_path}.notification_group_ids",
                main_route=route,
            )
            notification_servers = _normalize_server_id_list(
                raw_entry.get("notification_server_ids", []),
                field=f"{entry_path}.notification_server_ids",
            )
            if notify_enabled:
                if not notification_groups:
                    raise GroupSharingConfigError(
                        f"{entry_path} 开启通报后至少需要一个通报群号"
                    )
                if not notification_servers:
                    raise GroupSharingConfigError(
                        f"{entry_path} 开启通报后至少需要一个服务器 ID"
                    )
                allowed_notification_groups = set(children) | {main_group_id}
                invalid_notification_groups = sorted(
                    set(notification_groups) - allowed_notification_groups
                )
                if invalid_notification_groups:
                    joined = "、".join(invalid_notification_groups)
                    raise GroupSharingConfigError(
                        f"{entry_path} 的通报群 {joined} "
                        "既不是当前 Q 群也不属于绑定子群"
                    )
            platforms = seen_main_groups.setdefault(main_group_id, set())
            if platform_routes_overlap(platform_id, platforms):
                raise GroupSharingConfigError(f"主群 {main_group_id} 被重复配置")
            platforms.add(platform_id)

            for child in children:
                owners = child_owner.setdefault(child, {})
                owner = (
                    next(iter(owners.values()), None)
                    if platform_id is None
                    else owners.get(platform_id) or owners.get(None)
                )
                if owner is not None:
                    raise GroupSharingConfigError(
                        f"子群 {child} 同时属于主群 {owner} 和 {main_group_id}"
                    )
                owners[platform_id] = main_group_id
            shares.append(
                GroupShare(
                    main_group_id=main_group_id,
                    child_group_ids=children,
                    notify_player_changes_enabled=notify_enabled,
                    notification_group_ids=notification_groups,
                    notification_server_ids=notification_servers,
                    platform_id=platform_id,
                    message_type=route.message_type,
                )
            )

        conflicting_groups = sorted(
            group_id
            for group_id in seen_main_groups.keys() & child_owner.keys()
            if None in seen_main_groups[group_id]
            or None in child_owner[group_id]
            or seen_main_groups[group_id].intersection(child_owner[group_id])
        )
        if conflicting_groups:
            joined = "、".join(conflicting_groups)
            raise GroupSharingConfigError(f"群 {joined} 不能同时作为主群和子群")
        return cls(tuple(shares))

    @property
    def enabled(self) -> bool:
        return bool(self._share_by_child)

    def main_group_for(
        self, group_id: str | None, *, platform_id: str | None = None
    ) -> str | None:
        share = self._share_for(self._share_by_child, group_id, platform_id)
        return share.main_group_id if share else None

    def share_for_main(
        self, group_id: str | None, *, platform_id: str | None = None
    ) -> GroupShare | None:
        return self._share_for(self._share_by_main, group_id, platform_id)

    @staticmethod
    def _share_for(
        shares: Mapping[tuple[str | None, str], GroupShare],
        group_id: str | None,
        platform_id: str | None,
    ) -> GroupShare | None:
        if group_id is None:
            return None
        route = group_route_for_lookup(group_id, platform_id)
        return shares.get((route.platform_id, route.group_id)) or shares.get(
            (None, route.group_id)
        )

    def notification_route_for_scope(
        self,
        scope_id: str,
    ) -> NotificationRoute | None:
        route = parse_scope_group_route(str(scope_id)) or GroupRouteKey(
            str(scope_id).strip()
        )
        share = self.share_for_main(route.group_id, platform_id=route.platform_id)
        if share is None or not share.notify_player_changes_enabled:
            return None
        return NotificationRoute(share=share, platform_id=route.platform_id)

    def resolve(
        self,
        *,
        raw_scope_id: str,
        group_id: str | None,
        platform_id: str | None,
    ) -> ScopeAccess:
        normalized_group_id = str(group_id or "").strip() or None
        parsed_scope = parse_scope_group_route(raw_scope_id)
        platform_key = (
            platform_id if platform_id and platform_id != "unknown-platform" else None
        ) or (parsed_scope.platform_id if parsed_scope else None)
        share = self._share_for(self._share_by_child, normalized_group_id, platform_key)
        if share is None:
            return ScopeAccess(raw_scope_id, raw_scope_id, normalized_group_id)

        if share.platform_id is None:
            self._observed_child_scopes.add(raw_scope_id)
        message_type = (
            share.message_type
            if share.platform_id is not None or parsed_scope is None
            else parsed_scope.message_type
        )
        platform_key = share.platform_id or platform_key or "unknown-platform"
        prefix = "session:" if raw_scope_id.startswith("session:") else ""
        main_scope_id = f"{prefix}{platform_key}:{message_type}:{share.main_group_id}"
        return ScopeAccess(
            raw_scope_id=raw_scope_id,
            data_scope_id=main_scope_id,
            group_id=normalized_group_id,
            main_group_id=share.main_group_id,
        )

    def is_child_scope_id(self, scope_id: str) -> bool:
        normalized = str(scope_id)
        if normalized in self._observed_child_scopes:
            return True
        route = parse_scope_group_route(normalized) or GroupRouteKey(normalized)
        return (route.platform_id, route.group_id) in self._share_by_child or (
            None,
            route.group_id,
        ) in self._share_by_child

    def to_export_list(self) -> list[dict[str, Any]]:
        return [
            {
                "enabled": True,
                "main_group_id": GroupRouteKey(
                    share.main_group_id, share.platform_id, share.message_type
                ).canonical,
                "child_group_ids": list(share.child_group_ids),
                "notify_player_changes_enabled": share.notify_player_changes_enabled,
                "notification_group_ids": list(share.notification_group_ids),
                "notification_server_ids": list(share.notification_server_ids),
            }
            for share in self.shares
        ]

    def to_config_entries(self) -> list[dict[str, Any]]:
        return [
            {"__template_key": "main_group", **entry} for entry in self.to_export_list()
        ]
