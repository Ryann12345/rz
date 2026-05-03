import sys
import os

try:
    import PySide6
    pyside6_dir = os.path.dirname(PySide6.__file__)
    plugin_dir = os.path.join(pyside6_dir, 'plugins', 'platforms')
    if os.path.exists(plugin_dir):
        os.environ['QT_QPA_PLATFORM_PLUGIN_PATH'] = plugin_dir
except ImportError:
    pass

import re
from datetime import datetime
from typing import List, Dict, Optional, Tuple
from dataclasses import dataclass
from enum import Enum

from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QListWidget, QListWidgetItem, QTextEdit, QGroupBox, QLabel,
    QPushButton, QFileDialog, QSplitter, QCheckBox, QComboBox,
    QScrollArea, QFrame, QStatusBar, QMessageBox
)
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QFont, QColor, QTextCharFormat, QSyntaxHighlighter, QTextCursor


class LogLevel(Enum):
    DEBUG = "DEBUG"
    INFO = "INFO"
    WARN = "WARN"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"
    
    @classmethod
    def from_string(cls, level_str: str) -> 'LogLevel':
        level_str = level_str.upper()
        if level_str == "WARNING":
            level_str = "WARN"
        for level in cls:
            if level.value == level_str:
                return level
        return cls.INFO
    
    @classmethod
    def get_order(cls) -> List['LogLevel']:
        return [cls.DEBUG, cls.INFO, cls.WARN, cls.ERROR, cls.CRITICAL]


@dataclass
class LogEntry:
    timestamp: datetime
    level: LogLevel
    message: str
    source_file: str
    original_line: str
    is_stack_trace: bool = False
    stack_trace_group: Optional[int] = None
    global_index: int = 0


LOG_PATTERNS = [
    re.compile(r'^(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}(?:[.,]\d+)?)\s+\[([A-Z]+)\]\s*(.+)$'),
    re.compile(r'^(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}(?:[.,]\d+)?)\s+([A-Z]+)\s+(.+)$'),
    re.compile(r'^\[([A-Z]+)\]\s+(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}(?:[.,]\d+)?)\s+(.+)$'),
]


def parse_timestamp(ts_str: str) -> datetime:
    ts_str = ts_str.replace(',', '.')
    try:
        if '.' in ts_str:
            return datetime.strptime(ts_str, '%Y-%m-%d %H:%M:%S.%f')
        else:
            return datetime.strptime(ts_str, '%Y-%m-%d %H:%M:%S')
    except ValueError:
        return datetime.now()


def is_stack_trace_line(line: str) -> bool:
    stripped = line.strip()
    if stripped.startswith('at ') or stripped.startswith('Caused by:'):
        return True
    if '\tat ' in line:
        return True
    return False


def parse_log_file(file_path: str) -> List[LogEntry]:
    entries: List[LogEntry] = []
    filename = os.path.basename(file_path)
    
    try:
        with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
            lines = f.readlines()
    except Exception as e:
        print(f"Error reading {file_path}: {e}")
        return entries
    
    current_stack_trace_group = 0
    last_log_entry: Optional[LogEntry] = None
    
    for line in lines:
        line = line.rstrip('\n')
        if not line.strip():
            continue
        
        matched = False
        for pattern in LOG_PATTERNS:
            match = pattern.match(line)
            if match:
                groups = match.groups()
                if len(groups) == 3:
                    if groups[0].startswith('20'):
                        ts_str = groups[0]
                        level_str = groups[1]
                        message = groups[2]
                    else:
                        level_str = groups[0]
                        ts_str = groups[1]
                        message = groups[2]
                    
                    level = LogLevel.from_string(level_str)
                    timestamp = parse_timestamp(ts_str)
                    
                    entry = LogEntry(
                        timestamp=timestamp,
                        level=level,
                        message=message,
                        source_file=filename,
                        original_line=line,
                        is_stack_trace=False,
                        stack_trace_group=None
                    )
                    entries.append(entry)
                    last_log_entry = entry
                    
                    if level in [LogLevel.ERROR, LogLevel.CRITICAL]:
                        current_stack_trace_group += 1
                        entry.stack_trace_group = current_stack_trace_group
                    
                    matched = True
                    break
        
        if not matched and last_log_entry:
            is_stack = is_stack_trace_line(line)
            if is_stack:
                entry = LogEntry(
                    timestamp=last_log_entry.timestamp,
                    level=last_log_entry.level,
                    message=line,
                    source_file=filename,
                    original_line=line,
                    is_stack_trace=True,
                    stack_trace_group=last_log_entry.stack_trace_group
                )
                entries.append(entry)
            elif last_log_entry.stack_trace_group and not line.strip().startswith('['):
                entry = LogEntry(
                    timestamp=last_log_entry.timestamp,
                    level=last_log_entry.level,
                    message=line,
                    source_file=filename,
                    original_line=line,
                    is_stack_trace=True,
                    stack_trace_group=last_log_entry.stack_trace_group
                )
                entries.append(entry)
    
    return entries


def merge_logs(logs_dict: Dict[str, List[LogEntry]]) -> List[LogEntry]:
    all_entries: List[LogEntry] = []
    for entries in logs_dict.values():
        all_entries.extend(entries)
    
    sorted_entries = sorted(all_entries, key=lambda x: x.timestamp)
    
    for i, entry in enumerate(sorted_entries):
        entry.global_index = i
    
    return sorted_entries


def get_error_context(entries: List[LogEntry], error_index: int, context_lines: int = 20) -> Tuple[List[LogEntry], LogEntry, List[LogEntry]]:
    if error_index < 0 or error_index >= len(entries):
        return [], None, []
    
    error_entry = entries[error_index]
    stack_group = error_entry.stack_trace_group
    
    before_start = max(0, error_index - context_lines)
    before = entries[before_start:error_index]
    
    after: List[LogEntry] = []
    for i in range(error_index + 1, min(len(entries), error_index + context_lines + 1)):
        entry = entries[i]
        after.append(entry)
    
    if stack_group:
        stack_entries = []
        for i in range(error_index, len(entries)):
            entry = entries[i]
            if entry.stack_trace_group == stack_group:
                stack_entries.append(entry)
            elif not entry.is_stack_trace:
                break
        after = stack_entries[1:] if len(stack_entries) > 1 else after
    
    return before, error_entry, after


class LLMAnalyzer:
    def __init__(self):
        self.api_key = os.environ.get("DEEPSEEK_API_KEY", "")
        self.api_base = "https://api.deepseek.com/v1"
        self.model = "deepseek-chat"
    
    def is_configured(self) -> bool:
        return bool(self.api_key.strip())
    
    def analyze_error(self, error_message: str, context_before: str, context_after: str) -> Dict[str, str]:
        if not self.is_configured():
            return {
                "summary": "⚠️ 未配置大模型 API Key。请设置 DEEPSEEK_API_KEY 环境变量。",
                "possible_causes": "1. 请在系统环境变量中配置 DEEPSEEK_API_KEY\n2. 或在设置中输入 API Key",
                "suggestions": "1. 访问 https://platform.deepseek.com/ 获取免费 API Key\n2. 配置环境变量后重启应用"
            }
        
        try:
            import requests
            
            prompt = f"""你是一个专业的日志分析专家。请分析以下错误日志：

**错误消息：**
{error_message}

**错误前上下文（20行）：**
{context_before}

**错误后上下文（含堆栈）：**
{context_after}

请用中文按以下格式分析：

1. **错误摘要**：用1-2句话概括这个错误是什么。

2. **可能原因**：列出3-5个可能的原因，用序号标注。

3. **处理建议**：给出具体的排查和解决步骤，用序号标注。

请直接给出答案，不要使用markdown格式的代码块。"""

            headers = {
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}"
            }
            
            data = {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": "你是一个专业的日志分析专家，擅长分析程序错误日志并给出解决方案。请用简洁、专业的中文回答。"},
                    {"role": "user", "content": prompt}
                ],
                "temperature": 0.7,
                "max_tokens": 2000
            }
            
            response = requests.post(
                f"{self.api_base}/chat/completions",
                headers=headers,
                json=data,
                timeout=60
            )
            
            if response.status_code == 200:
                result = response.json()
                content = result['choices'][0]['message']['content']
                
                summary = ""
                causes = ""
                suggestions = ""
                
                lines = content.split('\n')
                current_section = None
                
                for line in lines:
                    line = line.strip()
                    if not line:
                        continue
                    
                    if '错误摘要' in line:
                        current_section = 'summary'
                        continue
                    elif '可能原因' in line:
                        current_section = 'causes'
                        continue
                    elif '处理建议' in line:
                        current_section = 'suggestions'
                        continue
                    
                    if current_section == 'summary':
                        summary += line + '\n'
                    elif current_section == 'causes':
                        causes += line + '\n'
                    elif current_section == 'suggestions':
                        suggestions += line + '\n'
                
                return {
                    "summary": summary.strip() or content,
                    "possible_causes": causes.strip() or "请查看完整分析",
                    "suggestions": suggestions.strip() or "请查看完整分析"
                }
            else:
                return {
                    "summary": f"API调用失败: {response.status_code}",
                    "possible_causes": "1. API Key 无效\n2. 网络连接问题\n3. API 服务不可用",
                    "suggestions": f"1. 检查 API Key 是否正确\n2. 检查网络连接\n3. 响应: {response.text[:200]}"
                }
                
        except ImportError:
            return {
                "summary": "需要安装 requests 库",
                "possible_causes": "1. 未安装 requests 库",
                "suggestions": "1. 运行: pip install requests"
            }
        except Exception as e:
            return {
                "summary": f"分析出错: {str(e)}",
                "possible_causes": "1. 网络连接问题\n2. API 配置错误\n3. 请求超时",
                "suggestions": "1. 检查网络连接\n2. 确认 API Key 配置正确\n3. 稍后重试"
            }


class LogHighlighter(QSyntaxHighlighter):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.formats = {}
        
        debug_format = QTextCharFormat()
        debug_format.setForeground(QColor("#888888"))
        self.formats[LogLevel.DEBUG] = debug_format
        
        info_format = QTextCharFormat()
        info_format.setForeground(QColor("#000000"))
        self.formats[LogLevel.INFO] = info_format
        
        warn_format = QTextCharFormat()
        warn_format.setForeground(QColor("#FF8C00"))
        self.formats[LogLevel.WARN] = warn_format
        
        error_format = QTextCharFormat()
        error_format.setForeground(QColor("#FF0000"))
        error_format.setFontWeight(QFont.Bold)
        self.formats[LogLevel.ERROR] = error_format
        
        critical_format = QTextCharFormat()
        critical_format.setForeground(QColor("#8B0000"))
        critical_format.setFontWeight(QFont.Bold)
        critical_format.setBackground(QColor("#FFE4E4"))
        self.formats[LogLevel.CRITICAL] = critical_format
        
        self.stack_trace_format = QTextCharFormat()
        self.stack_trace_format.setForeground(QColor("#A52A2A"))
    
    def highlightBlock(self, text):
        if '\tat' in text or text.strip().startswith('at '):
            self.setFormat(0, len(text), self.stack_trace_format)
            return
        
        for level, fmt in self.formats.items():
            if f"[{level.value}]" in text or f"{level.value} " in text:
                self.setFormat(0, len(text), fmt)
                break


class AnalysisThread(QThread):
    finished_signal = Signal(dict)
    error_signal = Signal(str)
    
    def __init__(self, analyzer: LLMAnalyzer, error_msg: str, before: str, after: str):
        super().__init__()
        self.analyzer = analyzer
        self.error_msg = error_msg
        self.before = before
        self.after = after
    
    def run(self):
        try:
            result = self.analyzer.analyze_error(self.error_msg, self.before, self.after)
            self.finished_signal.emit(result)
        except Exception as e:
            self.error_signal.emit(str(e))


class LogAnalyzerWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("日志排查工具 v1.0")
        self.setMinimumSize(1400, 800)
        
        self.logs_dict: Dict[str, List[LogEntry]] = {}
        self.all_entries: List[LogEntry] = []
        self.filtered_entries: List[LogEntry] = []
        self.llm_analyzer = LLMAnalyzer()
        self.current_error_index = -1
        
        self.init_ui()
        self.create_menu()
        self.load_sample_logs()
    
    def init_ui(self):
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QHBoxLayout(central_widget)
        main_layout.setContentsMargins(5, 5, 5, 5)
        main_layout.setSpacing(5)
        
        left_splitter = QSplitter(Qt.Horizontal)
        left_panel = self.create_left_panel()
        left_splitter.addWidget(left_panel)
        
        right_splitter = QSplitter(Qt.Horizontal)
        middle_panel = self.create_middle_panel()
        right_panel = self.create_right_panel()
        right_splitter.addWidget(middle_panel)
        right_splitter.addWidget(right_panel)
        right_splitter.setSizes([700, 400])
        
        left_splitter.addWidget(right_splitter)
        left_splitter.setSizes([280, 1100])
        
        main_layout.addWidget(left_splitter)
        
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        self.status_bar.showMessage("就绪 - 请导入日志文件或使用内置示例")
    
    def create_left_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(5, 5, 5, 5)
        layout.setSpacing(10)
        
        import_group = QGroupBox("日志文件")
        import_layout = QVBoxLayout(import_group)
        
        btn_layout = QHBoxLayout()
        self.import_btn = QPushButton("导入日志...")
        self.import_btn.clicked.connect(self.import_logs)
        self.clear_btn = QPushButton("清空")
        self.clear_btn.clicked.connect(self.clear_logs)
        self.sample_btn = QPushButton("加载示例")
        self.sample_btn.clicked.connect(self.load_sample_logs)
        btn_layout.addWidget(self.import_btn)
        btn_layout.addWidget(self.clear_btn)
        import_layout.addWidget(self.sample_btn)
        import_layout.addLayout(btn_layout)
        
        self.file_list = QListWidget()
        self.file_list.setMaximumHeight(120)
        import_layout.addWidget(self.file_list)
        
        layout.addWidget(import_group)
        
        level_group = QGroupBox("日志级别筛选")
        level_layout = QVBoxLayout(level_group)
        
        self.level_checkboxes = {}
        for level in LogLevel.get_order():
            cb = QCheckBox(level.value)
            cb.setChecked(True)
            cb.stateChanged.connect(self.apply_filters)
            level_layout.addWidget(cb)
            self.level_checkboxes[level] = cb
        
        layout.addWidget(level_group)
        
        file_filter_group = QGroupBox("文件筛选")
        file_filter_layout = QVBoxLayout(file_filter_group)
        
        self.file_filter_combo = QComboBox()
        self.file_filter_combo.addItem("全部文件")
        self.file_filter_combo.currentIndexChanged.connect(self.apply_filters)
        file_filter_layout.addWidget(self.file_filter_combo)
        
        layout.addWidget(file_filter_group)
        
        error_jump_group = QGroupBox("错误快速定位")
        error_jump_layout = QVBoxLayout(error_jump_group)
        
        jump_btn_layout = QHBoxLayout()
        self.prev_error_btn = QPushButton("上一个错误")
        self.prev_error_btn.clicked.connect(self.jump_to_prev_error)
        self.next_error_btn = QPushButton("下一个错误")
        self.next_error_btn.clicked.connect(self.jump_to_next_error)
        jump_btn_layout.addWidget(self.prev_error_btn)
        jump_btn_layout.addWidget(self.next_error_btn)
        error_jump_layout.addLayout(jump_btn_layout)
        
        self.error_count_label = QLabel("错误数: 0 / 0")
        error_jump_layout.addWidget(self.error_count_label)
        
        layout.addWidget(error_jump_group)
        
        api_group = QGroupBox("大模型配置")
        api_layout = QVBoxLayout(api_group)
        
        api_status = "✅ 已配置" if self.llm_analyzer.is_configured() else "⚠️ 未配置"
        self.api_status_label = QLabel(f"状态: {api_status}")
        api_layout.addWidget(self.api_status_label)
        
        api_hint = QLabel("设置 DEEPSEEK_API_KEY 环境变量")
        api_hint.setWordWrap(True)
        api_hint.setStyleSheet("color: #666; font-size: 11px;")
        api_layout.addWidget(api_hint)
        
        layout.addWidget(api_group)
        
        layout.addStretch()
        return panel
    
    def create_middle_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(5, 5, 5, 5)
        
        toolbar = QHBoxLayout()
        title = QLabel("日志时间线")
        title.setFont(QFont("Microsoft YaHei", 12, QFont.Bold))
        toolbar.addWidget(title)
        toolbar.addStretch()
        
        self.log_count_label = QLabel("显示: 0 条")
        toolbar.addWidget(self.log_count_label)
        layout.addLayout(toolbar)
        
        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.setFont(QFont("Consolas", 10))
        self.log_text.setLineWrapMode(QTextEdit.NoWrap)
        self.highlighter = LogHighlighter(self.log_text.document())
        
        self.log_text.cursorPositionChanged.connect(self.on_cursor_position_changed)
        
        layout.addWidget(self.log_text)
        
        return panel
    
    def create_right_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(5, 5, 5, 5)
        layout.setSpacing(10)
        
        title = QLabel("智能分析面板")
        title.setFont(QFont("Microsoft YaHei", 12, QFont.Bold))
        layout.addWidget(title)
        
        summary_group = QGroupBox("错误摘要")
        summary_layout = QVBoxLayout(summary_group)
        self.summary_text = QTextEdit()
        self.summary_text.setReadOnly(True)
        self.summary_text.setFont(QFont("Microsoft YaHei", 10))
        self.summary_text.setMaximumHeight(80)
        summary_layout.addWidget(self.summary_text)
        layout.addWidget(summary_group)
        
        context_group = QGroupBox("上下文 (前后20行)")
        context_layout = QVBoxLayout(context_group)
        self.context_text = QTextEdit()
        self.context_text.setReadOnly(True)
        self.context_text.setFont(QFont("Consolas", 9))
        self.context_text.setLineWrapMode(QTextEdit.NoWrap)
        context_layout.addWidget(self.context_text)
        layout.addWidget(context_group)
        
        causes_group = QGroupBox("可能原因")
        causes_layout = QVBoxLayout(causes_group)
        self.causes_text = QTextEdit()
        self.causes_text.setReadOnly(True)
        self.causes_text.setFont(QFont("Microsoft YaHei", 10))
        self.causes_text.setMaximumHeight(100)
        causes_layout.addWidget(self.causes_text)
        layout.addWidget(causes_group)
        
        suggestions_group = QGroupBox("处理建议")
        suggestions_layout = QVBoxLayout(suggestions_group)
        self.suggestions_text = QTextEdit()
        self.suggestions_text.setReadOnly(True)
        self.suggestions_text.setFont(QFont("Microsoft YaHei", 10))
        self.suggestions_text.setMaximumHeight(120)
        suggestions_layout.addWidget(self.suggestions_text)
        layout.addWidget(suggestions_group)
        
        btn_layout = QHBoxLayout()
        self.analyze_btn = QPushButton("🧠 用AI分析当前错误")
        self.analyze_btn.clicked.connect(self.analyze_current_error)
        self.analyze_btn.setMinimumHeight(40)
        btn_layout.addWidget(self.analyze_btn)
        layout.addLayout(btn_layout)
        
        return panel
    
    def create_menu(self):
        menubar = self.menuBar()
        
        file_menu = menubar.addMenu("文件(&F)")
        import_action = file_menu.addAction("导入日志文件...")
        import_action.triggered.connect(self.import_logs)
        load_sample_action = file_menu.addAction("加载示例日志")
        load_sample_action.triggered.connect(self.load_sample_logs)
        file_menu.addSeparator()
        exit_action = file_menu.addAction("退出")
        exit_action.triggered.connect(self.close)
        
        view_menu = menubar.addMenu("视图(&V)")
        filter_errors_action = view_menu.addAction("只看错误")
        filter_errors_action.triggered.connect(self.filter_only_errors)
        
        help_menu = menubar.addMenu("帮助(&H)")
        about_action = help_menu.addAction("关于")
        about_action.triggered.connect(self.show_about)
    
    def import_logs(self):
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "选择日志文件",
            "",
            "日志文件 (*.log *.txt);;所有文件 (*.*)"
        )
        
        if files:
            for file_path in files:
                filename = os.path.basename(file_path)
                if filename in self.logs_dict:
                    continue
                entries = parse_log_file(file_path)
                if entries:
                    self.logs_dict[filename] = entries
            
            self.refresh_ui()
            self.status_bar.showMessage(f"已导入 {len(self.logs_dict)} 个文件，共 {len(self.all_entries)} 条日志")
    
    def clear_logs(self):
        self.logs_dict = {}
        self.all_entries = []
        self.filtered_entries = []
        self.current_error_index = -1
        self.refresh_ui()
        self.status_bar.showMessage("已清空所有日志")
    
    def load_sample_logs(self):
        self.logs_dict = {}
        sample_files = [
            "sample_log_1.log",
            "sample_log_2.log",
            "sample_log_3.log",
            "sample_log_4.log"
        ]
        
        loaded_count = 0
        for filename in sample_files:
            file_path = os.path.join(os.path.dirname(__file__), filename)
            if os.path.exists(file_path):
                entries = parse_log_file(file_path)
                if entries:
                    self.logs_dict[filename] = entries
                    loaded_count += 1
            else:
                sample_content = self.get_sample_log_content(filename)
                if sample_content:
                    entries = self.parse_sample_content(sample_content, filename)
                    if entries:
                        self.logs_dict[filename] = entries
                        loaded_count += 1
        
        if loaded_count > 0:
            self.refresh_ui()
            self.status_bar.showMessage(f"已加载 {loaded_count} 个示例日志文件")
        else:
            self.status_bar.showMessage("未找到示例日志文件")
    
    def get_sample_log_content(self, filename: str) -> str:
        samples = {
            "sample_log_1.log": """2026-05-02 08:00:00 [INFO] 应用程序启动 - 版本: 2.1.0
2026-05-02 08:00:02 [DEBUG] 加载配置文件: /opt/app/config/application.yml
2026-05-02 08:00:05 [INFO] 数据库连接池初始化 - 最大连接数: 50
2026-05-02 08:00:08 [INFO] 连接数据库成功 - localhost:3306/app_db
2026-05-02 08:01:00 [INFO] 启动HTTP服务 - 端口: 8080
2026-05-02 08:01:03 [INFO] 注册到服务发现中心: consul-server:8500
2026-05-02 08:05:10 [INFO] 请求处理: GET /api/users/1001 - 耗时: 23ms
2026-05-02 08:05:15 [DEBUG] 查询用户信息: user_id=1001, cache_hit=true
2026-05-02 08:10:00 [WARN] 健康检查响应时间过长: 850ms (阈值: 500ms)
2026-05-02 08:10:05 [DEBUG] GC执行: young_gc, 耗时: 45ms, 释放内存: 128MB""",
            
            "sample_log_2.log": """2026-05-02 08:12:00 [INFO] 订单服务处理请求 - order_id: ORD-2024-001234
2026-05-02 08:12:02 [DEBUG] 验证用户权限 - user_id: 5001, role: VIP
2026-05-02 08:12:05 [INFO] 查询商品库存 - product_id: SKU-8823
2026-05-02 08:12:08 [ERROR] 数据库连接异常 - Cannot get connection from pool
2026-05-02 08:12:08 [ERROR] com.mysql.cj.jdbc.exceptions.CommunicationsException: Communications link failure
2026-05-02 08:12:08 [ERROR] 	at com.mysql.cj.jdbc.ConnectionImpl.createNewIO(ConnectionImpl.java:833)
2026-05-02 08:12:08 [ERROR] 	at com.mysql.cj.jdbc.ConnectionImpl.<init>(ConnectionImpl.java:453)
2026-05-02 08:12:08 [ERROR] 	at com.zaxxer.hikari.pool.PoolBase.newConnection(PoolBase.java:359)
2026-05-02 08:12:08 [ERROR] Caused by: java.net.SocketTimeoutException: connect timed out
2026-05-02 08:12:08 [ERROR] 	at java.base/java.net.PlainSocketImpl.socketConnect(Native Method)
2026-05-02 08:12:10 [WARN] 订单处理失败，进入重试队列 - order_id: ORD-2024-001234, 重试次数: 1/3
2026-05-02 08:15:00 [INFO] 订单重试处理 - order_id: ORD-2024-001234
2026-05-02 08:15:03 [INFO] 数据库连接恢复
2026-05-02 08:15:05 [INFO] 订单处理成功 - order_id: ORD-2024-001234""",
            
            "sample_log_3.log": """2026-05-02 08:20:00 [INFO] 批量数据导入任务开始 - 批次: BATCH-20241201-001
2026-05-02 08:20:05 [INFO] 读取CSV文件: /data/import/users_20241201.csv, 预计行数: 50000
2026-05-02 08:25:00 [DEBUG] 已处理 10000 条记录
2026-05-02 08:30:00 [DEBUG] 已处理 20000 条记录
2026-05-02 08:35:00 [DEBUG] 已处理 30000 条记录
2026-05-02 08:35:30 [WARN] JVM堆内存使用率已达 85% - 建议关注
2026-05-02 08:40:00 [DEBUG] 已处理 40000 条记录
2026-05-02 08:42:15 [ERROR] OutOfMemoryError: Java heap space
2026-05-02 08:42:15 [ERROR] java.lang.OutOfMemoryError: Java heap space
2026-05-02 08:42:15 [ERROR] 	at java.base/java.util.Arrays.copyOf(Arrays.java:3537)
2026-05-02 08:42:15 [ERROR] 	at java.base/java.util.ArrayList.ensureCapacity(ArrayList.java:251)
2026-05-02 08:42:15 [ERROR] 	at com.example.service.DataImportService.processRecord(DataImportService.java:156)
2026-05-02 08:42:20 [CRITICAL] 批量导入任务异常终止 - 批次: BATCH-20241201-001
2026-05-02 08:42:20 [CRITICAL] 已处理记录数: 42350, 失败记录数: 1
2026-05-02 08:45:00 [INFO] JVM堆内存已释放 - 当前使用率: 35%""",
            
            "sample_log_4.log": """2026-05-02 09:00:00 [INFO] 用户登录请求 - username: admin@example.com, IP: 192.168.1.100
2026-05-02 09:00:02 [INFO] 密码验证成功 - user_id: 1
2026-05-02 09:00:05 [INFO] 生成JWT令牌 - 有效期: 2小时
2026-05-02 09:10:00 [INFO] 调用支付服务 - transaction_id: TXN-99887766
2026-05-02 09:10:03 [DEBUG] 构建支付请求 - amount: 999.00, currency: CNY
2026-05-02 09:10:05 [WARN] 支付服务响应时间: 4800ms (超时阈值: 5000ms)
2026-05-02 09:10:06 [INFO] 支付成功 - transaction_id: TXN-99887766
2026-05-02 09:15:00 [INFO] 缓存预热任务开始
2026-05-02 09:15:30 [INFO] 缓存预热完成 - 加载 15000 条数据
2026-05-02 09:20:00 [ERROR] NullPointerException - 调用下游服务时发生空指针异常
2026-05-02 09:20:00 [ERROR] java.lang.NullPointerException: Cannot invoke "String.length()" because "userName" is null
2026-05-02 09:20:00 [ERROR] 	at com.example.service.UserService.validateUser(UserService.java:89)
2026-05-02 09:20:00 [ERROR] 	at com.example.controller.UserController.getUser(UserController.java:45)
2026-05-02 09:20:05 [WARN] 请求处理异常 - 返回 500 Internal Server Error
2026-05-02 09:30:00 [INFO] 系统运行状态检查 - CPU: 45%, Memory: 62%, Disk: 78%
2026-05-02 09:30:10 [INFO] 定时任务执行完成 - 清理过期会话: 156 个"""
        }
        return samples.get(filename, "")
    
    def parse_sample_content(self, content: str, filename: str) -> List[LogEntry]:
        entries: List[LogEntry] = []
        lines = content.split('\n')
        
        current_stack_trace_group = 0
        last_log_entry: Optional[LogEntry] = None
        
        for line in lines:
            line = line.rstrip('\n')
            if not line.strip():
                continue
            
            matched = False
            for pattern in LOG_PATTERNS:
                match = pattern.match(line)
                if match:
                    groups = match.groups()
                    if len(groups) == 3:
                        if groups[0].startswith('20'):
                            ts_str = groups[0]
                            level_str = groups[1]
                            message = groups[2]
                        else:
                            level_str = groups[0]
                            ts_str = groups[1]
                            message = groups[2]
                        
                        level = LogLevel.from_string(level_str)
                        timestamp = parse_timestamp(ts_str)
                        
                        entry = LogEntry(
                            timestamp=timestamp,
                            level=level,
                            message=message,
                            source_file=filename,
                            original_line=line,
                            is_stack_trace=False,
                            stack_trace_group=None
                        )
                        entries.append(entry)
                        last_log_entry = entry
                        
                        if level in [LogLevel.ERROR, LogLevel.CRITICAL]:
                            current_stack_trace_group += 1
                            entry.stack_trace_group = current_stack_trace_group
                        
                        matched = True
                        break
            
            if not matched and last_log_entry:
                is_stack = is_stack_trace_line(line)
                if is_stack:
                    entry = LogEntry(
                        timestamp=last_log_entry.timestamp,
                        level=last_log_entry.level,
                        message=line,
                        source_file=filename,
                        original_line=line,
                        is_stack_trace=True,
                        stack_trace_group=last_log_entry.stack_trace_group
                    )
                    entries.append(entry)
                elif last_log_entry.stack_trace_group and not line.strip().startswith('['):
                    entry = LogEntry(
                        timestamp=last_log_entry.timestamp,
                        level=last_log_entry.level,
                        message=line,
                        source_file=filename,
                        original_line=line,
                        is_stack_trace=True,
                        stack_trace_group=last_log_entry.stack_trace_group
                    )
                    entries.append(entry)
        
        return entries
    
    def refresh_ui(self):
        self.all_entries = merge_logs(self.logs_dict)
        
        self.file_list.clear()
        for filename in self.logs_dict.keys():
            self.file_list.addItem(filename)
        
        self.file_filter_combo.clear()
        self.file_filter_combo.addItem("全部文件")
        for filename in self.logs_dict.keys():
            self.file_filter_combo.addItem(filename)
        
        self.apply_filters()
    
    def apply_filters(self):
        if not self.all_entries:
            self.filtered_entries = []
            self.log_text.clear()
            self.log_count_label.setText("显示: 0 条")
            return
        
        selected_levels = []
        for level, cb in self.level_checkboxes.items():
            if cb.isChecked():
                selected_levels.append(level)
        
        selected_file = self.file_filter_combo.currentText()
        
        self.filtered_entries = []
        for entry in self.all_entries:
            if entry.level not in selected_levels:
                continue
            if selected_file != "全部文件" and entry.source_file != selected_file:
                continue
            self.filtered_entries.append(entry)
        
        self.update_log_display()
        self.update_error_count()
    
    def update_log_display(self):
        self.log_text.clear()
        
        if not self.filtered_entries:
            self.log_count_label.setText("显示: 0 条")
            return
        
        lines = []
        for i, entry in enumerate(self.filtered_entries):
            ts_str = entry.timestamp.strftime('%Y-%m-%d %H:%M:%S')
            level_str = f"[{entry.level.value}]"
            file_info = f"({entry.source_file})"
            line = f"{ts_str} {level_str:12} {file_info:25} {entry.message}"
            lines.append(line)
        
        self.log_text.setPlainText('\n'.join(lines))
        self.log_count_label.setText(f"显示: {len(self.filtered_entries)} 条")
    
    def update_error_count(self):
        error_count = 0
        total_errors = 0
        
        for entry in self.filtered_entries:
            if entry.level in [LogLevel.ERROR, LogLevel.CRITICAL] and not entry.is_stack_trace:
                total_errors += 1
        
        if self.current_error_index >= 0 and self.current_error_index < len(self.filtered_entries):
            current_filtered_index = -1
            for i, entry in enumerate(self.filtered_entries):
                if entry.level in [LogLevel.ERROR, LogLevel.CRITICAL] and not entry.is_stack_trace:
                    error_count += 1
                if entry.global_index == self.filtered_entries[self.current_error_index].global_index:
                    current_filtered_index = error_count
                    break
            
            if current_filtered_index >= 0:
                self.error_count_label.setText(f"错误数: {current_filtered_index} / {total_errors}")
            else:
                self.error_count_label.setText(f"错误数: 0 / {total_errors}")
        else:
            self.error_count_label.setText(f"错误数: 0 / {total_errors}")
    
    def filter_only_errors(self):
        for level, cb in self.level_checkboxes.items():
            if level in [LogLevel.ERROR, LogLevel.CRITICAL]:
                cb.setChecked(True)
            else:
                cb.setChecked(False)
        
        self.file_filter_combo.setCurrentIndex(0)
        self.apply_filters()
    
    def jump_to_prev_error(self):
        if not self.filtered_entries:
            return
        
        current_pos = self.log_text.textCursor().blockNumber()
        
        for i in range(min(current_pos - 1, len(self.filtered_entries) - 1), -1, -1):
            entry = self.filtered_entries[i]
            if entry.level in [LogLevel.ERROR, LogLevel.CRITICAL] and not entry.is_stack_trace:
                self.current_error_index = i
                self.jump_to_line(i)
                self.auto_analyze_error(i)
                return
        
        QMessageBox.information(self, "提示", "没有找到上一个错误")
    
    def jump_to_next_error(self):
        if not self.filtered_entries:
            return
        
        current_pos = self.log_text.textCursor().blockNumber()
        
        for i in range(current_pos + 1, len(self.filtered_entries)):
            entry = self.filtered_entries[i]
            if entry.level in [LogLevel.ERROR, LogLevel.CRITICAL] and not entry.is_stack_trace:
                self.current_error_index = i
                self.jump_to_line(i)
                self.auto_analyze_error(i)
                return
        
        QMessageBox.information(self, "提示", "没有找到下一个错误")
    
    def jump_to_line(self, line_index: int):
        cursor = self.log_text.textCursor()
        cursor.movePosition(QTextCursor.Start)
        for _ in range(line_index):
            cursor.movePosition(QTextCursor.Down)
        
        cursor.select(QTextCursor.LineUnderCursor)
        self.log_text.setTextCursor(cursor)
        self.log_text.ensureCursorVisible()
        
        self.update_error_count()
    
    def on_cursor_position_changed(self):
        cursor = self.log_text.textCursor()
        line_num = cursor.blockNumber()
        
        if 0 <= line_num < len(self.filtered_entries):
            entry = self.filtered_entries[line_num]
            if entry.level in [LogLevel.ERROR, LogLevel.CRITICAL] and not entry.is_stack_trace:
                self.current_error_index = line_num
                self.auto_analyze_error(line_num)
    
    def auto_analyze_error(self, error_index: int):
        if error_index < 0 or error_index >= len(self.filtered_entries):
            return
        
        entry = self.filtered_entries[error_index]
        
        actual_index = -1
        for i, e in enumerate(self.all_entries):
            if e.global_index == entry.global_index:
                actual_index = i
                break
        
        if actual_index < 0:
            return
        
        before, error_entry, after = get_error_context(self.all_entries, actual_index, 20)
        
        before_text = '\n'.join([e.original_line for e in before])
        error_text = error_entry.original_line if error_entry else ""
        after_text = '\n'.join([e.original_line for e in after])
        
        context_display = f"=== 错误前 (20行) ===\n{before_text}\n\n=== 错误行 ===\n{error_text}\n\n=== 错误后 ===\n{after_text}"
        self.context_text.setPlainText(context_display)
        
        self.summary_text.setPlainText("⏳ 正在使用AI分析...")
        self.causes_text.setPlainText("分析中...")
        self.suggestions_text.setPlainText("分析中...")
        
        self.analysis_thread = AnalysisThread(
            self.llm_analyzer,
            error_text,
            before_text,
            after_text
        )
        self.analysis_thread.finished_signal.connect(self.on_analysis_finished)
        self.analysis_thread.error_signal.connect(self.on_analysis_error)
        self.analysis_thread.start()
    
    def analyze_current_error(self):
        if self.current_error_index < 0 or self.current_error_index >= len(self.filtered_entries):
            QMessageBox.warning(self, "警告", "请先点击一条错误日志")
            return
        
        self.auto_analyze_error(self.current_error_index)
    
    def on_analysis_finished(self, result: Dict[str, str]):
        self.summary_text.setPlainText(result.get("summary", ""))
        self.causes_text.setPlainText(result.get("possible_causes", ""))
        self.suggestions_text.setPlainText(result.get("suggestions", ""))
        self.status_bar.showMessage("AI分析完成")
    
    def on_analysis_error(self, error_msg: str):
        self.summary_text.setPlainText(f"分析出错: {error_msg}")
        self.causes_text.setPlainText("")
        self.suggestions_text.setPlainText("")
        self.status_bar.showMessage(f"分析失败: {error_msg}")
    
    def show_about(self):
        QMessageBox.about(
            self,
            "关于",
            "日志排查工具 v1.0\n\n"
            "功能:\n"
            "- 支持多日志文件合并查看\n"
            "- 按时间线排序显示\n"
            "- 按日志级别和文件筛选\n"
            "- 错误快速定位\n"
            "- AI智能分析错误原因\n\n"
            "使用 DeepSeek API 进行AI分析\n"
            "请设置环境变量 DEEPSEEK_API_KEY"
        )


def main():
    app = QApplication(sys.argv)
    app.setStyle('Fusion')
    
    window = LogAnalyzerWindow()
    window.show()
    
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
