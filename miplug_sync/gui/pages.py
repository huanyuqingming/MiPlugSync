from __future__ import annotations

import html
from pathlib import Path
from typing import Any

from PySide6.QtCore import QEvent, QLocale, QObject, QRegularExpression, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QRegularExpressionValidator
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .icons import svg_icon, svg_pixmap
from .state import GuiState
from .theme import AMBER, MUTED, RED, channel_text, format_local_time, humanize_result
from .widgets import (
    GradientBar,
    IconButton,
    NoWheelDoubleSpinBox,
    NoWheelSpinBox,
    PowerButton,
    StatusCard,
    StatusPill,
    ToggleSwitch,
)


def _section(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _muted(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("Muted")
    label.setWordWrap(True)
    return label


def _mono(text: str, *, muted: bool = False) -> QLabel:
    label = QLabel(text)
    label.setObjectName("MonoMuted" if muted else "Mono")
    label.setTextInteractionFlags(
        label.textInteractionFlags() | Qt.TextInteractionFlag.TextSelectableByMouse
    )
    return label


def _page_header(title: str, subtitle: str, action: QWidget | None = None) -> QWidget:
    container = QWidget()
    layout = QHBoxLayout(container)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(16)
    title_box = QVBoxLayout()
    title_box.setSpacing(4)
    title_label = QLabel(title)
    title_label.setObjectName("PageTitle")
    subtitle_label = QLabel(subtitle)
    subtitle_label.setObjectName("Subtitle")
    subtitle_label.setWordWrap(False)
    subtitle_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    title_box.addWidget(title_label)
    title_box.addWidget(subtitle_label)
    layout.addLayout(title_box, 1)
    if action is not None:
        layout.addWidget(action, 0, Qt.AlignmentFlag.AlignVCenter)
    return container


class SettingsWheelFilter(QObject):
    """Route wheel input on form controls to page scrolling only."""

    def __init__(self, scroll_area: QScrollArea, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.scroll_area = scroll_area

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 (Qt API)
        if event.type() == QEvent.Type.Wheel:
            # Re-dispatch the original event to the scroll-area viewport so Qt
            # uses exactly the same wheel speed and phase handling as normal
            # page scrolling, without letting the focused control consume it.
            QApplication.sendEvent(self.scroll_area.viewport(), event)
            return True
        return False


class DashboardPage(QWidget):
    request_refresh = Signal()
    request_power = Signal(bool)
    request_bypass = Signal(bool)
    request_service_control = Signal(str)
    request_fast_startup = Signal(bool)

    def __init__(self, state: GuiState, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.state = state
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.dashboard_scroll = QScrollArea()
        self.dashboard_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.dashboard_scroll.setWidgetResizable(True)
        self.dashboard_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.dashboard_scroll.viewport().setAutoFillBackground(False)
        content = QWidget()
        content.setObjectName("DashboardContent")
        content.setMinimumHeight(590)
        self.dashboard_scroll.setWidget(content)
        outer.addWidget(self.dashboard_scroll, 1)
        root = QVBoxLayout(content)
        root.setContentsMargins(28, 18, 28, 24)
        root.setSpacing(18)

        self.refresh_button = IconButton("刷新状态", "refresh")
        self.refresh_button.clicked.connect(self.request_refresh.emit)
        root.addWidget(_page_header("状态总览", "同步管理米家智能插座与本机开关机状态", self.refresh_button))

        power_card = QFrame()
        self.power_card = power_card
        power_card.setObjectName("PowerCard")
        power_card.setMinimumHeight(132)
        power_layout = QHBoxLayout(power_card)
        power_layout.setContentsMargins(24, 16, 24, 16)
        power_layout.setSpacing(22)

        self.power_button = PowerButton()
        self.power_button.clicked.connect(self._toggle_power)
        power_layout.addWidget(self.power_button, 0, Qt.AlignmentFlag.AlignVCenter)

        power_text = QVBoxLayout()
        power_text.setSpacing(8)
        state_row = QHBoxLayout()
        state_row.setSpacing(10)
        self.power_state = QLabel("正在连接…")
        self.power_state.setObjectName("PowerState")
        self.power_badge = StatusPill("● 状态未知", "neutral")
        self.channel_pill = StatusPill("通道 —", "info")
        state_row.addWidget(self.power_state)
        state_row.addWidget(self.power_badge)
        state_row.addStretch(1)
        power_text.addLayout(state_row)
        meta_row = QHBoxLayout()
        meta_row.setSpacing(10)
        meta_row.addWidget(self.channel_pill)
        meta_row.addStretch(1)
        power_text.addLayout(meta_row)
        self.last_result_label = QLabel("最近操作：尚无记录")
        self.last_result_label.setObjectName("HeroHint")
        self.last_result_label.setWordWrap(True)
        power_text.addWidget(self.last_result_label)
        power_text.addStretch(1)
        power_layout.addLayout(power_text, 1)

        separator = QFrame()
        separator.setObjectName("Divider")
        separator.setFixedWidth(1)
        separator.setFixedHeight(64)
        power_layout.addWidget(separator)

        bypass_box = QVBoxLayout()
        bypass_box.setSpacing(8)
        bypass_title_row = QHBoxLayout()
        bypass_title_row.setSpacing(10)
        bypass_title = QLabel("本次关机保持通电")
        bypass_title.setObjectName("HeroTitle")
        bypass_title_row.addWidget(bypass_title)
        bypass_title_row.addStretch(1)
        self.bypass_switch = ToggleSwitch()
        self.bypass_switch.toggled.connect(self.request_bypass.emit)
        bypass_title_row.addWidget(self.bypass_switch)
        bypass_box.addLayout(bypass_title_row)
        bypass_hint = QLabel("开启后，本次关机将跳过自动断电")
        bypass_hint.setObjectName("HeroHint")
        bypass_hint.setWordWrap(True)
        bypass_box.addWidget(bypass_hint)
        bypass_box.addStretch(1)
        bypass_container = QWidget()
        bypass_container.setFixedWidth(220)
        bypass_container.setLayout(bypass_box)
        power_layout.addWidget(bypass_container)
        root.addWidget(power_card)

        grid = QGridLayout()
        self.health_grid = grid
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(16)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        grid.setRowStretch(0, 1)
        grid.setRowStretch(1, 1)

        self.service_card = StatusCard("Windows 服务", "service")
        self.service_card.setMinimumHeight(152)
        self.service_detail = _muted("正在查询后台服务状态…")
        self.service_card.content.addWidget(self.service_detail)
        self.service_card.content.addStretch(1)
        service_actions = QHBoxLayout()
        service_actions.setSpacing(8)
        self.start_button = IconButton("启动", "power")
        self.restart_button = IconButton("重启", "refresh")
        self.start_button.clicked.connect(lambda: self.request_service_control.emit("Start"))
        self.restart_button.clicked.connect(lambda: self.request_service_control.emit("Restart"))
        service_actions.addWidget(self.start_button)
        service_actions.addWidget(self.restart_button)
        service_actions.addStretch(1)
        self.service_card.content.addLayout(service_actions)
        grid.addWidget(self.service_card, 0, 0)

        self.battery_card = StatusCard("电池保护", "battery")
        self.battery_card.setMinimumHeight(152)
        battery_top = QHBoxLayout()
        battery_top.setSpacing(10)
        self.battery_state = QLabel("—")
        self.battery_state.setObjectName("BatteryValue")
        self.ac_pill = StatusPill("供电方式未知", "neutral")
        battery_top.addWidget(self.battery_state)
        battery_top.addStretch(1)
        battery_top.addWidget(self.ac_pill)
        self.battery_card.content.addLayout(battery_top)
        self.battery_progress = GradientBar()
        self.battery_card.content.addWidget(self.battery_progress)
        self.battery_detail = _muted("等待电池状态…")
        self.battery_card.content.addWidget(self.battery_detail)
        self.battery_card.content.addStretch(1)
        grid.addWidget(self.battery_card, 0, 1)

        self.fast_card = StatusCard("Windows 快速启动", "fast")
        self.fast_card.setMinimumHeight(152)
        self.fast_detail = _muted("正在检测快速启动状态…")
        self.fast_card.content.addWidget(self.fast_detail)
        self.fast_card.content.addStretch(1)
        fast_control_row = QHBoxLayout()
        fast_control_row.setSpacing(10)
        fast_label = QLabel("启用快速启动")
        fast_label.setObjectName("HeroHint")
        fast_control_row.addWidget(fast_label)
        fast_control_row.addStretch(1)
        self.fast_switch = ToggleSwitch()
        self.fast_switch.toggled.connect(self.request_fast_startup.emit)
        fast_control_row.addWidget(self.fast_switch)
        self.fast_card.content.addLayout(fast_control_row)
        grid.addWidget(self.fast_card, 1, 0)

        self.device_card = StatusCard("设备连接", "device")
        self.device_card.setMinimumHeight(152)
        device_grid = QGridLayout()
        device_grid.setHorizontalSpacing(14)
        device_grid.setVerticalSpacing(8)
        device_grid.setColumnStretch(0, 0)
        device_grid.setColumnStretch(1, 1)
        self.device_model = _mono("—")
        self.device_ip = _mono("—")
        self.device_latency = _mono("—")
        self.device_seen = _mono("—")
        self.token_pill = StatusPill("令牌未配置", "error")
        rows = (
            ("设备型号", self.device_model),
            ("局域网 IP", self.device_ip),
            ("最近延迟", self.device_latency),
            ("最近通信", self.device_seen),
        )
        for row, (key, value) in enumerate(rows):
            key_label = QLabel(key)
            key_label.setObjectName("Muted")
            device_grid.addWidget(key_label, row, 0)
            if row == 1:
                ip_row = QHBoxLayout()
                ip_row.setSpacing(8)
                ip_row.addWidget(value)
                ip_row.addWidget(self.token_pill)
                ip_row.addStretch(1)
                device_grid.addLayout(ip_row, row, 1)
            else:
                device_grid.addWidget(value, row, 1)
        self.device_card.content.addLayout(device_grid)
        self.device_card.content.addStretch(1)
        grid.addWidget(self.device_card, 1, 1)
        root.addLayout(grid, 1)

        state.snapshot_changed.connect(self.update_snapshot)
        state.service_changed.connect(self.update_service)
        state.busy_changed.connect(self.update_busy)
        self.update_snapshot(state.snapshot)
        self.update_service(state.service)

    def _toggle_power(self, _checked: bool = False) -> None:
        self.request_power.emit(self.power_button.state() != "on")

    def update_snapshot(self, snapshot: dict[str, Any]) -> None:
        plug = _section(snapshot.get("plug"))
        battery = _section(snapshot.get("battery"))
        fast = _section(snapshot.get("fast_startup"))
        last_result = snapshot.get("last_result")
        service_connected = bool(snapshot.get("service_running"))
        online = bool(plug.get("online")) and service_connected
        unconfigured = plug.get("configured") is False
        state_value = plug.get("state")

        if not snapshot:
            power_state = "unknown"
            main_state = "正在连接…"
            badge_text = "● 状态未知"
            badge_tone = "neutral"
        elif not service_connected:
            power_state = "unknown"
            main_state = "服务未连接"
            badge_text = "● 服务离线"
            badge_tone = "error"
        elif unconfigured:
            power_state = "unknown"
            main_state = "设备未配置"
            badge_text = "● 待配置"
            badge_tone = "warning"
        elif not online:
            power_state = "unknown"
            main_state = "设备离线"
            badge_text = "● 设备离线"
            badge_tone = "error"
        elif state_value is True:
            power_state = "on"
            main_state = "插座已通电"
            badge_text = "● 已通电"
            badge_tone = "info"
        elif state_value is False:
            power_state = "off"
            main_state = "插座已断电"
            badge_text = "● 已断电"
            badge_tone = "neutral"
        else:
            power_state = "unknown"
            main_state = "状态未知"
            badge_text = "● 状态未知"
            badge_tone = "neutral"

        self.power_button.blockSignals(True)
        self.power_button.set_state(power_state)
        self.power_button.blockSignals(False)
        self.power_state.setText(main_state)
        self.power_badge.setText(badge_text)
        self.power_badge.set_tone(badge_tone)
        self.channel_pill.setText(channel_text(plug.get("channel")))
        self.channel_pill.set_tone("info" if online else "neutral")

        if isinstance(last_result, dict):
            action = humanize_result(last_result.get("message"))
            seen = format_local_time(plug.get("last_seen"))
            self.last_result_label.setText(f"最近操作：{action} · {seen}")
        elif unconfigured:
            self.last_result_label.setText("请前往「策略与设置」填写插座 IP 与 32 位 Token")
        else:
            self.last_result_label.setText("最近操作：尚无记录")

        self.bypass_switch.blockSignals(True)
        self.bypass_switch.setChecked(bool(snapshot.get("bypass_next_shutdown")))
        self.bypass_switch.blockSignals(False)

        percent = battery.get("percent")
        usable = bool(battery.get("usable"))
        threshold = battery.get("threshold", 15)
        protected = bool(battery.get("protected"))
        self.battery_state.setText(f"{percent}%" if isinstance(percent, int) else "不可用")
        self.battery_progress.set_value(percent if isinstance(percent, int) else 0)
        self.battery_progress.set_warning(protected or (isinstance(percent, int) and percent < 20))
        ac = battery.get("ac_online")
        self.ac_pill.setText("交流电供电" if ac is True else "电池供电" if ac is False else "供电方式未知")
        self.ac_pill.set_tone("success" if ac is True else "warning" if ac is False else "neutral")
        if not usable:
            self.battery_detail.setText("电量不可用 · 关机时将保持通电")
        elif protected:
            self.battery_detail.setText(f"低电量保护阈值 {threshold}% · 低于阈值，关机将保持通电")
        else:
            self.battery_detail.setText(f"低电量保护阈值 {threshold}% · 当前电量充足，允许关机断电")
        self.battery_card.set_status(
            "电量充足" if usable and not protected else "低电量保护" if usable else "电量未知",
            "success" if usable and not protected else "warning" if usable else "error",
        )

        enabled = fast.get("enabled")
        self.fast_card.set_status(
            "已禁用" if enabled is False else "已开启" if enabled is True else "检测中",
            "success" if enabled is False else "warning" if enabled is True else "neutral",
        )
        self.fast_detail.setText(
            "已禁用，关机时可正常触发断电"
            if enabled is False
            else "已开启，可能影响关机拦截，建议禁用"
            if enabled is True
            else "等待服务返回系统设置"
        )
        self.fast_switch.blockSignals(True)
        self.fast_switch.setChecked(enabled is True)
        self.fast_switch.blockSignals(False)
        self.fast_switch.setEnabled(
            enabled is not None and service_connected and not self.state.is_busy("fast_startup")
        )

        self.device_card.set_status(
            "待配置" if unconfigured else "在线" if online else "离线",
            "warning" if unconfigured else "success" if online else "error",
        )
        self.device_model.setText(str(plug.get("model") or "未知设备"))
        self.device_ip.setText(str(plug.get("ip") or "—"))
        token_configured = bool(plug.get("token_configured"))
        self.token_pill.setText("令牌已配置" if token_configured else "令牌未配置")
        self.token_pill.set_tone("success" if token_configured else "error")
        elapsed = plug.get("last_elapsed_ms")
        self.device_latency.setText(f"{elapsed:.0f} ms" if isinstance(elapsed, (int, float)) else "—")
        self.device_seen.setText(format_local_time(plug.get("last_seen")))

        self.power_button.setEnabled(not self.state.is_busy("power") and service_connected and not unconfigured)
        self.bypass_switch.setEnabled(not self.state.is_busy("bypass") and service_connected)
        self.refresh_button.setEnabled(not self.state.is_busy("refresh"))

    def update_service(self, service: dict[str, Any]) -> None:
        status = str(service.get("status", "unknown"))
        labels = {
            "running": "运行中",
            "stopped": "已停止",
            "start_pending": "正在启动…",
            "stop_pending": "正在停止…",
            "continue_pending": "正在继续…",
            "pause_pending": "正在暂停…",
            "paused": "已暂停",
            "not_installed": "未安装",
            "unavailable": "仅支持 Windows",
            "unknown": "状态未知",
        }
        running = bool(service.get("running")) or status == "running"
        self.service_card.set_status(
            "● 运行中" if running else "● 已停止" if status in {"stopped", "not_installed"} else labels.get(status, status),
            "success" if running else "error" if status in {"stopped", "not_installed"} else "warning",
        )
        self.service_detail.setText(
            "后台服务正在运行，可自动响应开关机事件"
            if running
            else str(service.get("message") or "服务已停止，可手动启动")
        )
        self.start_button.setEnabled(not running and not self.state.is_busy("service_query"))
        self.restart_button.setEnabled(service.get("exists") is not False and not self.state.is_busy("service_query"))

    def update_busy(self, operation: str, busy: bool) -> None:
        if operation == "power":
            plug = _section(self.state.snapshot.get("plug"))
            self.power_button.setEnabled(
                not busy
                and bool(self.state.snapshot.get("service_running"))
                and plug.get("configured") is not False
            )
        elif operation == "bypass":
            self.bypass_switch.setEnabled(not busy)
        elif operation == "refresh":
            self.refresh_button.setText("刷新中…" if busy else "刷新状态")
            self.refresh_button.setEnabled(not busy)
        elif operation == "service_query":
            running = bool(self.state.service.get("running"))
            self.start_button.setEnabled(not busy and not running)
            self.restart_button.setEnabled(not busy and self.state.service.get("exists") is not False)
        elif operation == "service_control":
            self.start_button.setEnabled(not busy)
            self.restart_button.setEnabled(not busy)
        elif operation == "fast_startup":
            fast = _section(self.state.snapshot.get("fast_startup"))
            self.fast_switch.setEnabled(
                not busy
                and fast.get("enabled") is not None
                and bool(self.state.snapshot.get("service_running"))
            )


class SettingsPage(QWidget):
    save_config_requested = Signal(dict)
    save_device_requested = Signal(str, str, str)
    test_connection_requested = Signal(str, str, str)

    def __init__(self, state: GuiState, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.state = state
        self._loading = False
        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 18, 28, 24)
        outer.setSpacing(16)
        outer.addWidget(_page_header("策略与设置", "配置保存在服务端，修改后自动生效"))

        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.viewport().setAutoFillBackground(False)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("SettingsContent")
        scroll.setWidget(content)
        root = QVBoxLayout(content)
        root.setContentsMargins(0, 0, 4, 0)
        root.setSpacing(16)

        self.strategy_card = StatusCard("同步策略", "settings", show_status=False)
        form = QFormLayout()
        form.setSpacing(12)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("本地直连（推荐）", "local")
        self.mode_combo.addItem("本地优先，云端备用", "local_first")
        self.mode_combo.addItem("云端模式", "cloud")
        self.threshold_spin = NoWheelSpinBox()
        self.threshold_spin.setRange(0, 100)
        self.threshold_spin.setSuffix("%")
        self.threshold_spin.setLocale(QLocale.c())
        self.threshold_spin.setKeyboardTracking(False)
        self.threshold_spin.setAccelerated(False)
        self.restart_combo = QComboBox()
        self.restart_combo.addItem("无法判断时关闭插座", "power_off")
        self.restart_combo.addItem("无法判断时保持通电", "keep_on")
        self.resume_switch = ToggleSwitch()
        form.addRow("通信模式", self.mode_combo)
        form.addRow("低电量保护阈值", self.threshold_spin)
        form.addRow("重启识别失败策略", self.restart_combo)
        form.addRow("休眠/唤醒后自动通电", self.resume_switch)
        self.strategy_card.content.addLayout(form)

        network_title = QLabel("开机联网重试")
        network_title.setObjectName("CardTitle")
        self.strategy_card.content.addWidget(network_title)
        network_form = QFormLayout()
        network_form.setSpacing(10)
        self.retry_total = NoWheelDoubleSpinBox()
        self.retry_initial = NoWheelDoubleSpinBox()
        self.retry_max = NoWheelDoubleSpinBox()
        for spin, low, high, suffix in (
            (self.retry_total, 5.0, 300.0, " 秒"),
            (self.retry_initial, 0.2, 10.0, " 秒"),
            (self.retry_max, 0.2, 30.0, " 秒"),
        ):
            spin.setRange(low, high)
            spin.setDecimals(1)
            spin.setSingleStep(0.5)
            spin.setSuffix(suffix)
            spin.setLocale(QLocale.c())
            spin.setKeyboardTracking(False)
            spin.setAccelerated(False)
        network_form.addRow("最长等待", self.retry_total)
        network_form.addRow("首次重试间隔", self.retry_initial)
        network_form.addRow("最大重试间隔", self.retry_max)
        self.strategy_card.content.addLayout(network_form)
        root.addWidget(self.strategy_card)

        self.device_card = StatusCard("设备连接与凭证", "device", show_status=False)
        device_form = QFormLayout()
        device_form.setSpacing(12)
        self.ip_edit = QLineEdit()
        self.ip_edit.setObjectName("Mono")
        self.ip_edit.setPlaceholderText("例如 192.168.1.20")
        self.ip_edit.setMaxLength(15)
        self.ip_edit.setValidator(
            QRegularExpressionValidator(QRegularExpression(r"[0-9.]*"), self.ip_edit)
        )
        self.model_edit = QLineEdit()
        self.model_edit.setObjectName("Mono")
        self.token_edit = QLineEdit()
        self.token_edit.setObjectName("Mono")
        self.token_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.token_edit.setMaxLength(32)
        self.token_edit.setValidator(
            QRegularExpressionValidator(QRegularExpression(r"[0-9a-fA-F]*"), self.token_edit)
        )
        self.token_edit.setPlaceholderText("已配置，留空则保持不变")
        self.token_edit.setClearButtonEnabled(True)
        device_form.addRow("插座 IP", self.ip_edit)
        device_form.addRow("设备型号", self.model_edit)
        device_form.addRow("本地 Token", self.token_edit)
        self.device_card.content.addLayout(device_form)
        self.device_hint = _muted("Token 只写入服务端受保护文件，界面不会回显已保存的明文。")
        self.device_card.content.addWidget(self.device_hint)

        self.token_guide_box = QFrame()
        self.token_guide_box.setObjectName("GuideBox")
        guide_layout = QVBoxLayout(self.token_guide_box)
        guide_layout.setContentsMargins(14, 12, 14, 12)
        guide_layout.setSpacing(6)
        guide_title = QLabel("如何获取插座 IP 与 32 位 Token？")
        guide_title.setObjectName("HeroTitle")
        guide_layout.addWidget(guide_title)
        self.token_guide_label = _muted(
            "1. 下载并运行开源工具 Xiaomi-cloud-tokens-extractor（token_extractor.exe 或 Python 脚本）。\n"
            "2. 登录方式输入 q（使用米家 App 扫码），服务器区域输入 cn（中国大陆）。\n"
            "3. 在输出中找到你的插座（如 cuco.plug.v3），复制 IP、MODEL 与 32 位 TOKEN 填入上方；\n"
            "   建议同时在路由器后台为插座绑定固定 IP，填好后先点「测试连接」再点「保存并生效」。"
        )
        guide_layout.addWidget(self.token_guide_label)
        guide_actions = QHBoxLayout()
        guide_actions.setSpacing(8)
        self.extractor_link_button = IconButton("下载提取工具 (GitHub)", "folder")
        self.extractor_link_button.clicked.connect(
            lambda: QDesktopServices.openUrl(
                QUrl("https://github.com/PiotrMachowski/Xiaomi-cloud-tokens-extractor/releases")
            )
        )
        self.token_doc_button = IconButton("查看详细配置文档", "logs")
        self.token_doc_button.clicked.connect(
            lambda: QDesktopServices.openUrl(
                QUrl("https://github.com/huanyuqingming/MiPlugSync/blob/main/docs/token-setup.md")
            )
        )
        guide_actions.addWidget(self.extractor_link_button)
        guide_actions.addWidget(self.token_doc_button)
        guide_actions.addStretch(1)
        guide_layout.addLayout(guide_actions)
        self.device_card.content.addWidget(self.token_guide_box)

        root.addWidget(self.device_card)
        root.addStretch(1)
        outer.addWidget(scroll, 1)

        actions = QHBoxLayout()
        actions.setSpacing(10)
        self.config_save_button = IconButton("保存并生效", "save")
        self.config_save_button.setObjectName("Primary")
        self.config_save_button.setIcon(svg_icon("save", "#06111F", 15))
        self.config_save_button.clicked.connect(self._save_config)
        self.test_button = IconButton("测试连接", "test")
        self.test_button.clicked.connect(
            lambda: self.test_connection_requested.emit(
                self.ip_edit.text().strip(),
                self.token_edit.text(),
                self.model_edit.text().strip(),
            )
        )
        actions.addWidget(self.config_save_button)
        actions.addWidget(self.test_button)
        actions.addStretch(1)
        outer.addLayout(actions)

        self._wheel_filter = SettingsWheelFilter(scroll, self)
        for widget in (
            self.mode_combo,
            self.threshold_spin,
            self.restart_combo,
            self.resume_switch,
            self.retry_total,
            self.retry_initial,
            self.retry_max,
            self.ip_edit,
            self.model_edit,
            self.token_edit,
        ):
            widget.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
            widget.installEventFilter(self._wheel_filter)

        state.config_changed.connect(self.update_config)
        state.snapshot_changed.connect(self._device_from_snapshot)
        state.busy_changed.connect(self.update_busy)
        self.update_config(state.config)
        self._device_from_snapshot(state.snapshot)

    def update_config(self, config: dict[str, Any]) -> None:
        if not config or self._loading:
            return
        self._loading = True
        try:
            network = _section(config.get("network"))
            shutdown = _section(config.get("shutdown"))
            plug = _section(config.get("plug"))
            mode_index = self.mode_combo.findData(config.get("mode"))
            if mode_index >= 0:
                self.mode_combo.setCurrentIndex(mode_index)
            threshold = shutdown.get("battery_min_percent", 15)
            self.threshold_spin.setValue(threshold if isinstance(threshold, int) else 15)
            restart_index = self.restart_combo.findData(shutdown.get("unknown_restart_policy"))
            if restart_index >= 0:
                self.restart_combo.setCurrentIndex(restart_index)
            self.resume_switch.blockSignals(True)
            self.resume_switch.setChecked(bool(shutdown.get("respond_to_resume", True)))
            self.resume_switch.blockSignals(False)
            self.retry_total.setValue(float(network.get("retry_total_seconds", 60.0)))
            self.retry_initial.setValue(float(network.get("retry_initial_seconds", 1.0)))
            self.retry_max.setValue(float(network.get("retry_max_seconds", 2.0)))
            if plug.get("ip") and not self.ip_edit.hasFocus():
                self.ip_edit.setText(str(plug.get("ip")))
            if plug.get("model") and not self.model_edit.hasFocus():
                self.model_edit.setText(str(plug.get("model")))
        finally:
            self._loading = False

    def _device_from_snapshot(self, snapshot: dict[str, Any]) -> None:
        if not snapshot:
            return
        plug = _section(snapshot.get("plug"))
        if plug.get("ip") and not self.ip_edit.hasFocus():
            self.ip_edit.setText(str(plug.get("ip")))
        if plug.get("model") and not self.model_edit.hasFocus():
            self.model_edit.setText(str(plug.get("model")))
        self.token_edit.setPlaceholderText(
            "已配置，留空则保持不变" if plug.get("token_configured") else "未配置，请输入 32 位 Token"
        )

    def _save_config(self) -> None:
        patch = {
            "mode": self.mode_combo.currentData(),
            "network": {
                "retry_total_seconds": self.retry_total.value(),
                "retry_initial_seconds": self.retry_initial.value(),
                "retry_max_seconds": self.retry_max.value(),
            },
            "shutdown": {
                "battery_min_percent": self.threshold_spin.value(),
                "unknown_restart_policy": self.restart_combo.currentData(),
                "respond_to_resume": self.resume_switch.isChecked(),
            },
        }
        ip = self.ip_edit.text().strip()
        model = self.model_edit.text().strip() or "cuco.plug.v3"
        token = self.token_edit.text().strip()
        plug = _section(self.state.snapshot.get("plug"))
        saved_ip = str(plug.get("ip") or _section(self.state.config.get("plug")).get("ip") or "")
        saved_model = str(plug.get("model") or _section(self.state.config.get("plug")).get("model") or "cuco.plug.v3")
        token_configured = bool(plug.get("token_configured"))
        has_device_input = bool(token) or (
            bool(ip) and (ip != saved_ip or model != saved_model or not token_configured)
        )
        if has_device_input:
            if not ip:
                self.state.notice.emit("请填写插座 IP 地址", False)
                return
            if token and len(token) != 32:
                self.state.notice.emit("Token 格式错误，请输入 32 位十六进制字符串", False)
                return
            if not token and not token_configured:
                self.state.notice.emit("请填写 32 位本地 Token", False)
                return
        self.save_config_requested.emit(patch)
        if has_device_input:
            self.save_device_requested.emit(ip, model, token)

    def update_busy(self, operation: str, busy: bool) -> None:
        if operation in {"config_save", "device_update", "connection_test"}:
            any_busy = any(self.state.is_busy(op) for op in ("config_save", "device_update", "connection_test"))
            self.config_save_button.setEnabled(not any_busy)
            self.test_button.setEnabled(not any_busy)
        if operation == "device_update" and not busy:
            self.token_edit.clear()


class LogsPage(QWidget):
    logs_requested = Signal(str, int)
    diagnostics_requested = Signal()

    def __init__(self, state: GuiState, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.state = state
        self._log_path = ""
        self._level = "ALL"
        self._active = False
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 18, 28, 24)
        root.setSpacing(14)
        root.addWidget(_page_header("运行日志", "查看服务事件与诊断信息，所有内容均不包含 Token"))

        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        filter_box = QFrame()
        filter_box.setObjectName("Card")
        filter_layout = QHBoxLayout(filter_box)
        filter_layout.setContentsMargins(4, 4, 4, 4)
        filter_layout.setSpacing(2)
        self.level_group = QButtonGroup(self)
        self.level_group.setExclusive(True)
        self.level_buttons: dict[str, QPushButton] = {}
        for level, text in (("ALL", "全部"), ("WARNING", "警告"), ("ERROR", "错误")):
            button = QPushButton(text)
            button.setObjectName("Filter")
            button.setCheckable(True)
            button.setChecked(level == "ALL")
            button.clicked.connect(lambda _checked=False, value=level: self._set_level(value))
            self.level_group.addButton(button)
            self.level_buttons[level] = button
            filter_layout.addWidget(button)
        toolbar.addWidget(filter_box)

        self.auto_check = QCheckBox("自动刷新")
        self.auto_check.setChecked(True)
        toolbar.addWidget(self.auto_check)
        toolbar.addStretch(1)
        self.refresh_button = IconButton("刷新", "refresh")
        self.refresh_button.clicked.connect(self.refresh)
        self.log_dir_button = IconButton("打开目录", "folder")
        self.log_dir_button.clicked.connect(lambda: self._open_directory(True))
        self.diagnostics_button = IconButton("复制诊断", "copy")
        self.diagnostics_button.clicked.connect(self.diagnostics_requested.emit)
        for button in (self.refresh_button, self.log_dir_button, self.diagnostics_button):
            toolbar.addWidget(button)
        root.addLayout(toolbar)

        terminal = QFrame()
        terminal.setObjectName("Terminal")
        terminal_layout = QVBoxLayout(terminal)
        terminal_layout.setContentsMargins(14, 12, 14, 12)
        terminal_layout.setSpacing(0)
        self.editor = QPlainTextEdit()
        self.editor.setObjectName("LogEditor")
        self.editor.setReadOnly(True)
        self.editor.setMaximumBlockCount(2000)
        self.editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        terminal_layout.addWidget(self.editor)
        root.addWidget(terminal, 1)

        self.path_label = _mono("日志路径 —", muted=True)
        root.addWidget(self.path_label)

        self.timer = QTimer(self)
        self.timer.setInterval(5000)
        self.timer.timeout.connect(self.refresh)
        self.auto_check.toggled.connect(self._on_auto_toggled)
        state.logs_changed.connect(self.display_logs)
        state.log_path_changed.connect(self.set_log_path)
        state.busy_changed.connect(self.update_busy)

    def _set_level(self, level: str) -> None:
        self._level = level
        self.refresh()

    def _on_auto_toggled(self, checked: bool) -> None:
        if checked and self._active and self.isVisible():
            self.timer.start()
        else:
            self.timer.stop()

    def set_active(self, active: bool) -> None:
        self._active = active
        if active:
            self.refresh()
        else:
            self.timer.stop()

    def hideEvent(self, event) -> None:  # noqa: N802 (Qt API)
        self.timer.stop()
        super().hideEvent(event)

    def showEvent(self, event) -> None:  # noqa: N802 (Qt API)
        super().showEvent(event)
        if self._active and self.auto_check.isChecked():
            self.timer.start()

    def refresh(self) -> None:
        self.timer.stop()
        if self.auto_check.isChecked() and self._active and self.isVisible():
            self.timer.start()
        self.logs_requested.emit(self._level, 1000)

    def display_logs(self, lines: list[str]) -> None:
        scrollbar = self.editor.verticalScrollBar()
        at_bottom = scrollbar.value() >= scrollbar.maximum() - 3
        self.editor.clear()
        for line in lines:
            upper = line.upper()
            if "ERROR" in upper or "CRITICAL" in upper:
                color = RED
            elif "WARNING" in upper or " WARN " in upper:
                color = AMBER
            else:
                color = MUTED
            self.editor.appendHtml(f'<span style="color:{color}">{html.escape(line)}</span>')
        if at_bottom:
            scrollbar.setValue(scrollbar.maximum())

    def set_log_path(self, path: str) -> None:
        self._log_path = path
        self.path_label.setText(f"日志路径  {path or '—'}")

    def _data_dir(self) -> Path:
        config = self.state.config
        value = config.get("data_dir") if isinstance(config, dict) else None
        if value:
            return Path(str(value))
        from miplug_sync.config import default_data_dir

        return default_data_dir()

    def _open_directory(self, logs: bool) -> None:
        path = Path(self._log_path) if logs and self._log_path else self._data_dir() / "logs" if logs else self._data_dir()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def update_busy(self, operation: str, busy: bool) -> None:
        if operation == "logs":
            self.refresh_button.setEnabled(not busy)
        elif operation == "diagnostics":
            self.diagnostics_button.setEnabled(not busy)
