"""Windows 11 Fluent-inspired dark glass styling for SnapTranslate."""

DARK_GLASS_QSS = """
QWidget {
    font-family: "Segoe UI Variable", "Segoe UI", sans-serif;
    color: #F1F5F9;
}

QFrame#CardContainer {
    background-color: rgba(15, 23, 42, 242);
    border: 1px solid rgba(56, 189, 248, 95);
    border-radius: 14px;
}

QFrame#LiveToolbar {
    background-color: rgba(15, 23, 42, 235);
    border: 1px solid rgba(56, 189, 248, 110);
    border-top-left-radius: 10px;
    border-top-right-radius: 10px;
}

QFrame#LiveSubtitle {
    background-color: rgba(15, 23, 42, 238);
    border: 1px solid rgba(148, 163, 184, 70);
    border-bottom-left-radius: 10px;
    border-bottom-right-radius: 10px;
}

QLabel#LangBadge {
    background-color: rgba(56, 189, 248, 36);
    color: #7DD3FC;
    border: 1px solid rgba(56, 189, 248, 70);
    border-radius: 8px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 600;
}

QLabel#MetaLabel {
    color: #94A3B8;
    font-size: 11px;
}

QLabel#StatusHint {
    color: #94A3B8;
    font-size: 12px;
}

QTextEdit#TranslatedView {
    background-color: transparent;
    border: none;
    color: #F8FAFC;
    font-size: 14px;
    selection-background-color: rgba(56, 189, 248, 90);
}

QTextEdit#OriginalView {
    background-color: rgba(30, 41, 59, 175);
    border: 1px solid rgba(148, 163, 184, 45);
    border-radius: 8px;
    color: #CBD5E1;
    font-size: 12px;
    padding: 6px;
    selection-background-color: rgba(56, 189, 248, 80);
}

QPushButton {
    background-color: rgba(30, 41, 59, 200);
    color: #E2E8F0;
    border: 1px solid rgba(148, 163, 184, 55);
    border-radius: 8px;
    padding: 5px 10px;
    font-size: 12px;
    font-weight: 500;
}

QPushButton:hover {
    background-color: rgba(51, 65, 85, 230);
    border-color: rgba(56, 189, 248, 140);
}

QPushButton:pressed {
    background-color: rgba(30, 41, 59, 255);
}

QPushButton#PrimaryBtn {
    background-color: rgba(14, 165, 233, 215);
    color: #082F49;
    border: 1px solid rgba(125, 211, 252, 160);
    font-weight: 600;
}

QPushButton#PrimaryBtn:hover {
    background-color: rgba(56, 189, 248, 240);
}

QPushButton#IconBtn {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 7px;
    padding: 3px 7px;
    font-size: 13px;
    color: #CBD5E1;
}

QPushButton#IconBtn:hover {
    background-color: rgba(148, 163, 184, 40);
    color: #F8FAFC;
}

QPushButton#IconBtn:checked {
    background-color: rgba(56, 189, 248, 55);
    border-color: rgba(56, 189, 248, 120);
    color: #7DD3FC;
}

QPushButton#CloseBtn {
    background-color: transparent;
    border: none;
    border-radius: 7px;
    padding: 3px 7px;
    font-size: 13px;
    color: #94A3B8;
}

QPushButton#CloseBtn:hover {
    background-color: rgba(239, 68, 68, 175);
    color: #FFFFFF;
}

QPushButton#LinkBtn {
    background-color: transparent;
    border: none;
    color: #7DD3FC;
    text-align: left;
    padding: 2px 4px;
    font-size: 11.5px;
}

QPushButton#LinkBtn:hover {
    color: #BAE6FD;
    text-decoration: underline;
}

QComboBox {
    background-color: rgba(30, 41, 59, 215);
    color: #E2E8F0;
    border: 1px solid rgba(148, 163, 184, 60);
    border-radius: 7px;
    padding: 3px 8px;
    font-size: 11.5px;
    min-height: 22px;
}

QComboBox:hover {
    border-color: rgba(56, 189, 248, 140);
}

QComboBox::drop-down {
    border: none;
    width: 18px;
}

QComboBox QAbstractItemView {
    background-color: #0F172A;
    color: #F1F5F9;
    border: 1px solid rgba(56, 189, 248, 95);
    selection-background-color: rgba(14, 165, 233, 160);
    outline: none;
}

QDialog, QMainWindow {
    background-color: #0B1120;
}

QTabWidget::pane {
    border: 1px solid rgba(148, 163, 184, 42);
    border-radius: 12px;
    background-color: #0F172A;
    top: -1px;
}

QTabBar::tab {
    background-color: transparent;
    color: #94A3B8;
    padding: 8px 16px;
    margin-right: 4px;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    font-size: 13px;
    font-weight: 600;
}

QTabBar::tab:selected {
    background-color: #0F172A;
    color: #38BDF8;
    border: 1px solid rgba(56, 189, 248, 90);
    border-bottom: none;
}

QTabBar::tab:hover:!selected {
    color: #E2E8F0;
    background-color: rgba(30, 41, 59, 120);
}

QFrame#SectionCard {
    background-color: #131D33;
    border: 1px solid rgba(148, 163, 184, 38);
    border-radius: 12px;
}

QPushButton#ActionTile {
    background-color: #162238;
    border: 1px solid rgba(56, 189, 248, 55);
    border-radius: 12px;
    padding: 10px 12px;
    text-align: left;
    color: #F8FAFC;
    font-size: 12.5px;
    font-weight: 600;
}

QPushButton#ActionTile:hover {
    background-color: #1C2C49;
    border-color: rgba(56, 189, 248, 190);
}

QPushButton#ActionTile:pressed {
    background-color: #0F1C33;
}

QPushButton#ShortcutRow {
    background-color: #131D33;
    border: 1px solid rgba(148, 163, 184, 38);
    border-radius: 11px;
    padding: 10px 14px;
    text-align: left;
    color: #F8FAFC;
    font-size: 13px;
    font-weight: 600;
}

QPushButton#ShortcutRow:hover {
    background-color: #1B2A47;
    border-color: rgba(56, 189, 248, 150);
}

QPushButton#LangPill {
    background-color: #162238;
    border: 1px solid rgba(148, 163, 184, 50);
    border-radius: 11px;
    padding: 11px 12px;
    color: #E2E8F0;
    font-size: 13px;
    font-weight: 600;
}

QPushButton#LangPill:hover {
    background-color: #1E2E4A;
    border-color: rgba(56, 189, 248, 150);
}

QPushButton#LangPill:checked {
    background-color: rgba(14, 165, 233, 52);
    border: 1.5px solid #38BDF8;
    color: #FFFFFF;
}

QLabel#KeyCap {
    background-color: rgba(15, 23, 42, 220);
    color: #7DD3FC;
    border: 1px solid rgba(56, 189, 248, 85);
    border-radius: 6px;
    padding: 2px 8px;
    font-size: 11.5px;
    font-weight: 700;
}

QTextEdit#QuickInput, QTextEdit#QuickOutput {
    background-color: #0B1222;
    border: 1px solid rgba(148, 163, 184, 55);
    border-radius: 9px;
    color: #F8FAFC;
    font-size: 13px;
    padding: 8px;
}

QTextEdit#QuickInput:focus {
    border-color: #38BDF8;
}

QLineEdit, QSpinBox {
    background-color: #1E293B;
    color: #F8FAFC;
    border: 1px solid rgba(148, 163, 184, 70);
    border-radius: 7px;
    padding: 5px 8px;
    font-size: 12.5px;
}

QLineEdit:focus, QSpinBox:focus {
    border-color: #38BDF8;
}

QCheckBox {
    spacing: 8px;
    font-size: 12.5px;
    color: #E2E8F0;
}

QScrollBar:vertical {
    background: transparent;
    width: 7px;
    margin: 2px 0;
}

QScrollBar::handle:vertical {
    background: rgba(148, 163, 184, 95);
    border-radius: 3px;
    min-height: 24px;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}
"""
