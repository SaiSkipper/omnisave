"""Colours, fonts and the Qt style sheet. Change the look of the whole app here."""

from __future__ import annotations

from ..core.platforms import Platform

BG = "#0E1015"
SIDEBAR = "#12151C"
PANEL = "#161A23"
CARD = "#1A1F2A"
CARD_HOVER = "#1F2532"
BORDER = "#252B39"
TEXT = "#ECEEF4"
MUTED = "#8A93A8"
SUBTLE = "#5D6578"
ACCENT = "#7C5CFF"
ACCENT_2 = "#FF4D8D"
SUCCESS = "#3DDC97"
DANGER = "#FF5C6C"
WARNING = "#FFB547"

FONT = "Segoe UI Variable Text, Segoe UI, Inter, sans-serif"

PLATFORM_COLORS: dict[Platform, str] = {
    Platform.YOUTUBE: "#FF3B30",
    Platform.INSTAGRAM: "#E1306C",
    Platform.TIKTOK: "#25F4EE",
    Platform.PINTEREST: "#E60023",
    Platform.OTHER: MUTED,
}

STYLE_SHEET = f"""
* {{
    font-family: {FONT};
    color: {TEXT};
    font-size: 10pt;
    outline: none;
}}
QMainWindow, QDialog, #root {{ background: {BG}; }}
QToolTip {{ background: {CARD}; color: {TEXT}; border: 1px solid {BORDER}; padding: 6px 8px; border-radius: 6px; }}

/* ---------- sidebar ---------- */
#sidebar {{ background: {SIDEBAR}; border-right: 1px solid {BORDER}; }}
#brand {{ font-size: 15pt; font-weight: 700; }}
#brandSub {{ color: {MUTED}; font-size: 8.5pt; }}
#navButton {{
    text-align: left; padding: 10px 14px; border: none; border-radius: 10px;
    color: {MUTED}; font-size: 10.5pt; font-weight: 600; background: transparent;
}}
#navButton:hover {{ background: {CARD}; color: {TEXT}; }}
#navButton:checked {{ background: {CARD_HOVER}; color: {TEXT}; }}
#sidebarFoot {{ color: {SUBTLE}; font-size: 8.5pt; }}

/* ---------- pages ---------- */
#pageTitle {{ font-size: 22pt; font-weight: 700; }}
#pageSubtitle {{ color: {MUTED}; font-size: 10.5pt; }}
#sectionTitle {{ font-size: 12pt; font-weight: 700; }}
#muted {{ color: {MUTED}; }}
#subtle {{ color: {SUBTLE}; font-size: 9pt; }}

/* ---------- the big link box ---------- */
#inputBar {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 16px; }}
#inputBar[focused="true"] {{ border: 1px solid {ACCENT}; }}
#urlInput {{ background: transparent; border: none; font-size: 11.5pt; padding: 6px 4px; selection-background-color: {ACCENT}; }}

QPushButton {{
    background: {CARD}; border: 1px solid {BORDER}; border-radius: 10px;
    padding: 8px 14px; font-weight: 600;
}}
QPushButton:hover {{ background: {CARD_HOVER}; border-color: #323a4c; }}
QPushButton:pressed {{ background: {PANEL}; }}
QPushButton:disabled {{ color: {SUBTLE}; }}
#primaryButton {{
    border: none; border-radius: 12px; padding: 10px 22px; font-size: 10.5pt; font-weight: 700;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {ACCENT}, stop:1 {ACCENT_2});
}}
#primaryButton:hover {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #8c70ff, stop:1 #ff649c); }}
#primaryButton:disabled {{ background: {CARD}; color: {SUBTLE}; }}
#ghostButton {{ background: transparent; border: none; color: {MUTED}; padding: 6px 10px; }}
#ghostButton:hover {{ color: {TEXT}; background: {CARD}; }}
#iconButton {{ background: transparent; border: none; border-radius: 8px; padding: 6px; }}
#iconButton:hover {{ background: {CARD_HOVER}; }}
#dangerButton {{ background: transparent; border: 1px solid #4a2630; color: {DANGER}; }}
#dangerButton:hover {{ background: #2a1820; }}

QComboBox, QSpinBox {{
    background: {CARD}; border: 1px solid {BORDER}; border-radius: 10px; padding: 7px 12px; min-height: 20px;
}}
QComboBox:hover, QSpinBox:hover {{ border-color: #323a4c; }}
QComboBox::drop-down {{ border: none; width: 24px; }}
QComboBox QAbstractItemView {{
    background: {CARD}; border: 1px solid {BORDER}; border-radius: 8px; padding: 4px;
    selection-background-color: {CARD_HOVER}; selection-color: {TEXT};
}}
QLineEdit {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: 10px; padding: 8px 12px; }}
QLineEdit:focus {{ border-color: {ACCENT}; }}
QCheckBox {{ spacing: 10px; }}
QCheckBox::indicator {{ width: 18px; height: 18px; border-radius: 5px; border: 1px solid {BORDER}; background: {CARD}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}

/* ---------- download cards ---------- */
#card {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: 14px; }}
#card:hover {{ background: {CARD_HOVER}; }}
#cardTitle {{ font-size: 10.5pt; font-weight: 700; }}
#settingsCard {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 14px; }}

QProgressBar {{ background: {BORDER}; border: none; border-radius: 3px; max-height: 6px; min-height: 6px; }}
QProgressBar::chunk {{
    border-radius: 3px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {ACCENT}, stop:1 {ACCENT_2});
}}
QProgressBar[state="done"]::chunk {{ background: {SUCCESS}; }}
QProgressBar[state="failed"]::chunk {{ background: {DANGER}; }}

/* ---------- lists & scroll ---------- */
QScrollArea, #scrollBody {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {BORDER}; border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: #323a4c; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ height: 0; background: none; }}

QTableWidget {{
    background: {PANEL}; border: 1px solid {BORDER}; border-radius: 14px; gridline-color: transparent;
    selection-background-color: {CARD_HOVER}; selection-color: {TEXT}; alternate-background-color: {CARD};
}}
QTableWidget::item {{ padding: 8px; border: none; }}
QHeaderView::section {{
    background: {PANEL}; color: {MUTED}; border: none; border-bottom: 1px solid {BORDER};
    padding: 10px 8px; font-weight: 700; font-size: 9pt;
}}

#toast {{
    background: {CARD_HOVER}; border: 1px solid {BORDER}; border-radius: 12px; padding: 10px 16px; font-weight: 600;
}}
#warningBox {{ background: #2a2216; border: 1px solid #4d3c1c; border-radius: 10px; padding: 10px 12px; color: {WARNING}; }}
"""
