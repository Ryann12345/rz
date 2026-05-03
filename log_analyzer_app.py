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


ERROR_RULES = [
    {
        "patterns": [
            "OutOfMemoryError",
            "Java heap space",
            "内存溢出",
            "OOM"
        ],
        "category": "内存错误",
        "summary": "JVM堆内存溢出错误。应用程序在尝试分配新对象时，堆内存空间不足。",
        "causes": [
            "1. 堆内存配置过小，无法处理当前数据量",
            "2. 批量处理数据时未分页，一次性加载过多数据到内存",
            "3. 存在内存泄漏，对象无法被GC回收",
            "4. 缓存数据过大且未设置过期策略",
            "5. 大对象（如大数组、大集合）持续创建"
        ],
        "suggestions": [
            "1. 增加JVM堆内存: -Xmx 调整（如 -Xmx4g）",
            "2. 检查批量处理逻辑，实现分页处理",
            "3. 使用内存分析工具（MAT、JProfiler）分析堆转储",
            "4. 检查缓存使用，设置合理的TTL和最大容量",
            "5. 查看GC日志，分析内存使用趋势",
            "6. 考虑使用流式处理或分批处理大数据集"
        ]
    },
    {
        "patterns": [
            "NullPointerException",
            "NPE",
            "空指针",
            "null",
            "Cannot invoke.*because.*is null"
        ],
        "category": "空指针异常",
        "summary": "空指针异常。代码尝试在一个null对象上调用方法或访问属性。",
        "causes": [
            "1. 方法返回值为null，但调用方未做空值检查",
            "2. 从集合、Map中获取的元素不存在，返回null",
            "3. 对象未正确初始化就被使用",
            "4. 数据库查询返回空结果，但代码假设一定有值",
            "5. 第三方API调用返回null，业务代码未处理"
        ],
        "suggestions": [
            "1. 检查堆栈指向的代码行，确认哪个对象为null",
            "2. 在使用对象前添加非空校验（if (obj != null)）",
            "3. 使用Optional避免显式null检查",
            "4. 检查方法返回值约定，是否可能返回null",
            "5. 建议添加@NonNull注解进行编译期检查",
            "6. 查看异常堆栈，定位具体的空值来源"
        ]
    },
    {
        "patterns": [
            "CommunicationsException",
            "Communications link failure",
            "connection timed out",
            "SocketTimeoutException",
            "ConnectException",
            "连接超时",
            "connection reset",
            "Connection refused"
        ],
        "category": "数据库连接错误",
        "summary": "数据库连接异常。应用程序无法与数据库建立连接或连接已断开。",
        "causes": [
            "1. 数据库服务器宕机或网络不可达",
            "2. 数据库连接池已耗尽，无法获取新连接",
            "3. 网络防火墙/安全组阻止了数据库端口访问",
            "4. 数据库连接超时时间设置过短",
            "5. 数据库连接长时间空闲被服务器关闭",
            "6. DNS解析问题导致无法解析数据库主机名"
        ],
        "suggestions": [
            "1. 检查数据库服务器是否正常运行",
            "2. 测试网络连通性: ping 数据库主机; telnet 数据库端口",
            "3. 检查连接池配置: 最大连接数、等待超时时间",
            "4. 考虑添加连接测试查询（validationQuery）",
            "5. 检查防火墙和安全组规则",
            "6. 查看数据库服务器的错误日志",
            "7. 考虑配置连接池的空闲连接检测"
        ]
    },
    {
        "patterns": [
            "SQLException",
            "SQL.*Exception",
            "sql.*error",
            "SQLSyntaxErrorException",
            "MySQLSyntaxErrorException",
            "ORA-",
            "PG::"
        ],
        "category": "SQL执行错误",
        "summary": "SQL执行异常。数据库执行SQL语句时发生错误。",
        "causes": [
            "1. SQL语法错误，拼写错误或关键字使用不当",
            "2. 表或列不存在，可能是表结构变更导致",
            "3. 数据类型不匹配，插入或查询的数据类型与表定义不符",
            "4. 主键冲突或唯一约束违反",
            "5. 外键约束违反，引用的记录不存在",
            "6. 权限不足，数据库用户无执行该操作的权限"
        ],
        "suggestions": [
            "1. 仔细检查异常消息中的SQL语句",
            "2. 检查表结构是否与代码预期一致",
            "3. 确认参数绑定是否正确，是否有SQL注入风险",
            "4. 检查数据类型映射是否正确",
            "5. 在数据库客户端手动执行SQL验证",
            "6. 检查数据库用户权限",
            "7. 开启SQL日志，查看实际执行的完整SQL"
        ]
    },
    {
        "patterns": [
            "ArrayIndexOutOfBoundsException",
            "IndexOutOfBoundsException",
            "StringIndexOutOfBoundsException",
            "数组越界",
            "索引越界"
        ],
        "category": "索引越界错误",
        "summary": "数组或集合索引越界异常。访问的索引超出了数组或集合的有效范围。",
        "causes": [
            "1. 循环条件错误，使用了 <= 而不是 <",
            "2. 假设数组/集合非空，但实际为空",
            "3. 字符串操作时索引超出长度",
            "4. 多线程下集合被修改，导致迭代器失效",
            "5. 分页计算错误，起始位置超出数据总量"
        ],
        "suggestions": [
            "1. 检查异常堆栈指向的数组/集合访问代码",
            "2. 访问前检查数组长度或集合大小",
            "3. 使用增强for循环或迭代器避免手动索引管理",
            "4. 检查循环边界条件是否正确",
            "5. 字符串操作前检查长度",
            "6. 考虑使用Optional处理可能为空的集合"
        ]
    },
    {
        "patterns": [
            "ClassCastException",
            "类型转换",
            "cannot be cast to"
        ],
        "category": "类型转换错误",
        "summary": "类型转换异常。尝试将一个对象强制转换为它不是的类型。",
        "causes": [
            "1. 从集合中获取对象时未做类型检查",
            "2. 泛型使用不当，原始类型与泛型混用",
            "3. 序列化/反序列化后类型不匹配",
            "4. 依赖库版本不一致导致类定义不同",
            "5. 反射操作时类型判断错误"
        ],
        "suggestions": [
            "1. 使用instanceof进行类型检查后再转换",
            "2. 正确使用泛型，避免原始类型",
            "3. 检查集合的泛型声明是否正确",
            "4. 考虑使用类型安全的容器（如TypeToken）",
            "5. 检查依赖库版本是否一致",
            "6. 查看异常信息中实际类型和期望类型"
        ]
    },
    {
        "patterns": [
            "IllegalArgumentException",
            "非法参数",
            "invalid argument",
            "parameter.*invalid"
        ],
        "category": "非法参数错误",
        "summary": "非法参数异常。方法接收到的参数不合法或不符合预期。",
        "causes": [
            "1. 传递了null给不接受null的方法",
            "2. 数值参数超出有效范围（如负数表示数量）",
            "3. 字符串参数格式不正确（如日期格式、邮箱格式）",
            "4. 枚举值不存在，传入了未定义的枚举常量",
            "5. 业务参数校验失败（如年龄为负数、金额为负）"
        ],
        "suggestions": [
            "1. 查看异常消息，了解具体是哪个参数非法",
            "2. 检查调用方传递的参数值",
            "3. 确认方法的参数约束文档",
            "4. 在调用方法前进行参数校验",
            "5. 建议使用Bean Validation（@NotNull, @Min等）",
            "6. 检查参数传递链路，追踪参数来源"
        ]
    },
    {
        "patterns": [
            "IllegalStateException",
            "状态异常",
            "invalid state"
        ],
        "category": "非法状态错误",
        "summary": "非法状态异常。对象或系统处于不允许执行当前操作的状态。",
        "causes": [
            "1. 在对象初始化完成前调用方法",
            "2. 尝试修改已关闭的资源（如已关闭的流、连接）",
            "3. 多线程下状态竞争，状态被其他线程修改",
            "4. 事务状态不正确（如已提交后再操作）",
            "5. 生命周期管理错误，重复初始化或过早销毁"
        ],
        "suggestions": [
            "1. 检查对象生命周期管理是否正确",
            "2. 确认资源是否已被关闭或释放",
            "3. 查看异常消息中的具体状态描述",
            "4. 检查多线程并发访问时的同步机制",
            "5. 添加状态检查日志，追踪状态变化",
            "6. 考虑使用状态模式管理对象状态"
        ]
    },
    {
        "patterns": [
            "NoSuchElementException",
            "元素不存在",
            "Optional.get"
        ],
        "category": "元素不存在错误",
        "summary": "元素不存在异常。尝试访问的元素不存在于集合或Optional中。",
        "causes": [
            "1. Optional.get()在值为null时调用",
            "2. 迭代器遍历到末尾后继续调用next()",
            "3. 从空集合中获取元素",
            "4. Map中不存在指定的key但强制获取",
            "5. 假设查询一定有结果，但实际返回空"
        ],
        "suggestions": [
            "1. 使用Optional.isPresent()检查后再get()",
            "2. 推荐使用Optional.orElse()或orElseGet()",
            "3. 使用迭代器前检查hasNext()",
            "4. 从Map获取时使用getOrDefault()",
            "5. 检查数据查询是否可能返回空结果",
            "6. 集合操作前检查是否为空"
        ]
    },
    {
        "patterns": [
            "IOException",
            "FileNotFoundException",
            "文件不存在",
            "文件找不到",
            "read error",
            "write error",
            "NoSuchFileException"
        ],
        "category": "IO错误",
        "summary": "IO操作异常。文件读写或网络IO操作失败。",
        "causes": [
            "1. 文件路径不存在或拼写错误",
            "2. 文件权限不足，无法读写",
            "3. 磁盘空间不足",
            "4. 文件被其他进程锁定",
            "5. 网络中断导致远程文件访问失败",
            "6. 路径包含特殊字符或编码问题"
        ],
        "suggestions": [
            "1. 检查文件路径是否正确存在",
            "2. 确认应用程序有文件读写权限",
            "3. 检查磁盘空间: df -h",
            "4. 检查文件是否被其他程序占用",
            "5. 检查目录权限和父目录是否存在",
            "6. 考虑使用绝对路径而非相对路径",
            "7. 检查文件名编码是否与系统一致"
        ]
    },
    {
        "patterns": [
            "TimeoutException",
            "SocketTimeoutException",
            "ReadTimeout",
            "ConnectTimeout",
            "超时",
            "timed out",
            "timeout"
        ],
        "category": "超时错误",
        "summary": "操作超时异常。某个操作在规定时间内未完成。",
        "causes": [
            "1. 下游服务响应缓慢或不可用",
            "2. 网络延迟高或网络不稳定",
            "3. 数据库查询执行时间过长",
            "4. 超时时间设置过短",
            "5. 服务器负载过高，处理能力不足",
            "6. DNS解析缓慢"
        ],
        "suggestions": [
            "1. 检查超时时间配置是否合理",
            "2. 监控下游服务的响应时间",
            "3. 检查网络连通性和延迟",
            "4. 分析慢查询日志，优化数据库查询",
            "5. 考虑添加重试机制和熔断机制",
            "6. 检查服务器CPU、内存、IO负载",
            "7. 考虑异步处理耗时操作"
        ]
    },
    {
        "patterns": [
            "SecurityException",
            "AccessDeniedException",
            "权限不足",
            "没有权限",
            "forbidden",
            "403",
            "Unauthorized",
            "401"
        ],
        "category": "权限错误",
        "summary": "权限不足异常。操作被安全策略或权限控制拒绝。",
        "causes": [
            "1. 当前用户/角色缺少执行该操作的权限",
            "2. JVM安全策略阻止了某些操作",
            "3. 文件系统权限不足",
            "4. 网络端口被防火墙阻止",
            "5. API调用缺少认证令牌或令牌无效",
            "6. 数据库用户权限不足"
        ],
        "suggestions": [
            "1. 检查当前用户的角色和权限配置",
            "2. 确认安全策略文件配置",
            "3. 检查文件/目录权限设置",
            "4. 检查API认证令牌是否有效",
            "5. 查看权限管理系统的日志",
            "6. 确认数据库用户拥有所需权限",
            "7. 检查防火墙和安全组规则"
        ]
    },
    {
        "patterns": [
            "ConcurrentModificationException",
            "并发修改",
            "concurrent modification"
        ],
        "category": "并发修改错误",
        "summary": "并发修改异常。在迭代过程中修改了集合，或多线程非安全地访问集合。",
        "causes": [
            "1. 在foreach循环中调用集合的remove/add方法",
            "2. 多线程同时修改非线程安全的集合",
            "3. 迭代器创建后集合结构被修改",
            "4. 使用ArrayList等非线程安全集合在多线程环境"
        ],
        "suggestions": [
            "1. 使用Iterator的remove()方法而非集合的remove()",
            "2. 使用线程安全的集合类（CopyOnWriteArrayList, ConcurrentHashMap）",
            "3. 在多线程访问时添加同步机制",
            "4. 考虑在迭代前创建副本进行修改",
            "5. 使用Java 8+的removeIf()方法",
            "6. 检查是否有隐式的并发访问"
        ]
    },
    {
        "patterns": [
            "NumberFormatException",
            "ParseException",
            "格式错误",
            "parse error",
            "无法解析",
            "For input string"
        ],
        "category": "格式解析错误",
        "summary": "格式解析异常。字符串无法转换为期望的数值类型或日期格式。",
        "causes": [
            "1. 字符串包含非数字字符，无法转为数字",
            "2. 日期格式字符串与实际格式不匹配",
            "3. 空字符串或null传递给解析方法",
            "4. 数值超出目标类型范围（如int放不下）",
            "5. 科学计数法或特殊格式未正确处理"
        ],
        "suggestions": [
            "1. 检查输入字符串的实际内容",
            "2. 使用正则表达式预校验格式",
            "3. 考虑使用NumberUtils工具类（Apache Commons Lang）",
            "4. 日期解析使用DateTimeFormatter并指定格式",
            "5. 添加异常处理，提供默认值或友好错误提示",
            "6. 检查是否有前后空格，使用trim()处理"
        ]
    },
    {
        "patterns": [
            "UnsupportedOperationException",
            "不支持的操作",
            "unsupported operation"
        ],
        "category": "不支持操作错误",
        "summary": "不支持的操作异常。尝试调用对象不支持的方法。",
        "causes": [
            "1. 使用Arrays.asList()返回的固定大小列表执行add/remove",
            "2. 调用Collections.unmodifiableList()的修改方法",
            "3. 某些集合视图不支持修改操作",
            "4. 子类未实现父类的可选方法",
            "5. 使用了旧版本API中不支持的新方法"
        ],
        "suggestions": [
            "1. 检查集合是否是不可修改视图",
            "2. Arrays.asList()如需修改，包装为new ArrayList<>()",
            "3. 查看API文档确认方法是否支持",
            "4. 检查依赖库版本是否匹配",
            "5. 使用支持修改的集合实现类",
            "6. 考虑创建集合的副本进行修改"
        ]
    },
    {
        "patterns": [
            "StackOverflowError",
            "栈溢出",
            "stack overflow"
        ],
        "category": "栈溢出错误",
        "summary": "栈溢出错误。方法调用递归过深或无限递归导致栈空间耗尽。",
        "causes": [
            "1. 递归方法缺少终止条件或条件永远不满足",
            "2. 递归深度过大，超出默认栈大小",
            "3. 循环依赖导致方法互相无限调用",
            "4. 大数据集使用递归处理而非迭代",
            "5. JVM栈大小配置过小"
        ],
        "suggestions": [
            "1. 检查递归方法的终止条件是否正确",
            "2. 考虑将递归改为迭代实现",
            "3. 对于树/图遍历，考虑使用显式栈",
            "4. 增加JVM栈大小: -Xss（如 -Xss2m）",
            "5. 检查是否有循环依赖导致的无限递归",
            "6. 优化递归算法，使用尾递归或记忆化"
        ]
    },
    {
        "patterns": [
            "ClassNotFoundException",
            "NoClassDefFoundError",
            "找不到类",
            "class not found",
            "LinkageError"
        ],
        "category": "类加载错误",
        "summary": "类加载异常。运行时无法找到编译时存在的类。",
        "causes": [
            "1. 缺少依赖jar包或依赖版本不匹配",
            "2. 类路径配置错误",
            "3. 依赖冲突，多个版本同一类存在",
            "4. 编译时依赖但运行时未提供（scope=provided）",
            "5. 类加载器隔离导致无法访问",
            "6. Jar包损坏或未正确部署"
        ],
        "suggestions": [
            "1. 检查缺失的类属于哪个依赖包",
            "2. 使用Maven dependency:tree分析依赖冲突",
            "3. 检查war/jar包中是否包含所需依赖",
            "4. 确认依赖的scope配置",
            "5. 检查类路径配置",
            "6. 考虑使用mvn dependency:resolve查看实际解析的版本",
            "7. 检查是否有类加载器隔离问题（如Tomcat、OSGi）"
        ]
    },
    {
        "patterns": [
            "InterruptedException",
            "中断异常",
            "interrupted"
        ],
        "category": "线程中断错误",
        "summary": "线程中断异常。线程在等待或休眠时被其他线程中断。",
        "causes": [
            "1. 其他线程调用了该线程的interrupt()方法",
            "2. 线程池关闭时中断正在执行的任务",
            "3. Future.cancel(true)取消任务",
            "4. 系统级别的中断信号",
            "5. 线程等待时间过长被主动中断"
        ],
        "suggestions": [
            "1. 正确处理InterruptedException，恢复中断状态",
            "2. 检查是否有其他线程主动中断",
            "3. 查看线程池配置和关闭策略",
            "4. 检查超时设置和取消逻辑",
            "5. 在catch块中恢复中断: Thread.currentThread().interrupt()",
            "6. 考虑使用更安全的并发工具类"
        ]
    }
]

GENERAL_ERROR_RULE = {
    "category": "通用错误",
    "summary": "应用程序运行时错误。需要结合更多上下文信息进行分析。",
    "causes": [
        "1. 业务逻辑执行过程中发生未预期的错误",
        "2. 数据状态不一致导致处理失败",
        "3. 依赖服务或组件返回错误",
        "4. 配置不正确导致运行时异常",
        "5. 并发或时序问题导致的偶发错误"
    ],
    "suggestions": [
        "1. 仔细阅读错误消息和异常堆栈",
        "2. 检查错误发生前后的上下文日志",
        "3. 查看是否有相关的WARN或INFO日志作为线索",
        "4. 确认配置是否正确",
        "5. 检查依赖服务是否正常",
        "6. 考虑是否存在并发或时序问题",
        "7. 配置API Key使用AI进行更深入的分析"
    ]
}


class RuleBasedAnalyzer:
    def __init__(self):
        self.rules = ERROR_RULES
    
    def match_rule(self, error_message: str, context_before: str, context_after: str) -> Dict:
        full_text = f"{error_message}\n{context_before}\n{context_after}".lower()
        
        for rule in self.rules:
            for pattern in rule["patterns"]:
                pattern_lower = pattern.lower()
                if pattern_lower in full_text:
                    return rule
        
        return GENERAL_ERROR_RULE
    
    def extract_keywords(self, error_message: str, context_before: str, context_after: str) -> List[str]:
        keywords = []
        full_text = f"{error_message}\n{context_before}\n{context_after}"
        
        keyword_patterns = [
            (r'(\w+Exception)', "异常类型"),
            (r'(\w+Error)', "错误类型"),
            (r'line (\d+)', "行号"),
            (r'class (\w+)', "类名"),
            (r'method (\w+)', "方法名"),
            (r'at ([\w.$]+)', "堆栈位置")
        ]
        
        import re
        for pattern, _ in keyword_patterns:
            matches = re.findall(pattern, full_text)
            keywords.extend(matches)
        
        return list(set(keywords))[:10]
    
    def analyze(self, error_message: str, context_before: str, context_after: str) -> Dict[str, str]:
        matched_rule = self.match_rule(error_message, context_before, context_after)
        keywords = self.extract_keywords(error_message, context_before, context_after)
        
        summary_parts = []
        if matched_rule["category"] != "通用错误":
            summary_parts.append(f"【{matched_rule['category']}】")
        summary_parts.append(matched_rule["summary"])
        if keywords:
            summary_parts.append(f"\n\n关键信息: {', '.join(keywords[:5])}")
        
        causes = '\n'.join(matched_rule["causes"])
        suggestions = '\n'.join(matched_rule["suggestions"])
        
        if matched_rule == GENERAL_ERROR_RULE and error_message:
            error_preview = error_message[:100] + "..." if len(error_message) > 100 else error_message
            summary_parts.append(f"\n\n原始错误: {error_preview}")
        
        return {
            "summary": ''.join(summary_parts),
            "possible_causes": causes,
            "suggestions": suggestions,
            "mode": "offline"
        }


class LLMAnalyzer:
    def __init__(self):
        self.api_key = os.environ.get("DEEPSEEK_API_KEY", "")
        self.api_base = "https://api.deepseek.com/v1"
        self.model = "deepseek-chat"
        self.rule_analyzer = RuleBasedAnalyzer()
        self._force_offline = False
    
    def is_api_configured(self) -> bool:
        return bool(self.api_key.strip())
    
    def get_analysis_mode(self) -> str:
        if self._force_offline or not self.is_api_configured():
            return "offline"
        return "api"
    
    def get_mode_display(self) -> str:
        if self._force_offline:
            return "🔒 离线规则分析（已禁用API）"
        elif self.is_api_configured():
            return "🚀 API智能分析（DeepSeek）"
        else:
            return "📘 离线规则分析（可配置API增强）"
    
    def set_force_offline(self, force: bool):
        self._force_offline = force
    
    def analyze_error(self, error_message: str, context_before: str, context_after: str) -> Dict[str, str]:
        use_api = self.is_api_configured() and not self._force_offline
        
        if use_api:
            try:
                result = self._call_api(error_message, context_before, context_after)
                result["mode"] = "api"
                return result
            except Exception as e:
                offline_result = self.rule_analyzer.analyze(error_message, context_before, context_after)
                offline_result["summary"] = f"[API分析失败，已降级到规则分析] {e}\n\n{offline_result['summary']}"
                offline_result["mode"] = "offline_fallback"
                return offline_result
        else:
            return self.rule_analyzer.analyze(error_message, context_before, context_after)
    
    def _call_api(self, error_message: str, context_before: str, context_after: str) -> Dict[str, str]:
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
            raise Exception(f"API返回错误: {response.status_code} - {response.text[:200]}")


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
        
        analysis_group = QGroupBox("智能分析模式")
        analysis_layout = QVBoxLayout(analysis_group)
        
        self.analysis_mode_label = QLabel()
        self.analysis_mode_label.setWordWrap(True)
        self.update_analysis_mode_display()
        analysis_layout.addWidget(self.analysis_mode_label)
        
        if self.llm_analyzer.is_api_configured():
            self.force_offline_cb = QCheckBox("强制使用离线规则分析")
            self.force_offline_cb.setChecked(self.llm_analyzer._force_offline)
            self.force_offline_cb.stateChanged.connect(self.on_force_offline_changed)
            analysis_layout.addWidget(self.force_offline_cb)
        
        mode_hint = QLabel()
        if self.llm_analyzer.is_api_configured():
            mode_hint.setText("💡 已配置DeepSeek API，可使用AI智能分析")
        else:
            mode_hint.setText("💡 设置 DEEPSEEK_API_KEY 环境变量可启用AI增强分析")
        mode_hint.setWordWrap(True)
        mode_hint.setStyleSheet("color: #666; font-size: 11px;")
        analysis_layout.addWidget(mode_hint)
        
        layout.addWidget(analysis_group)
        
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
    
    def update_analysis_mode_display(self):
        if hasattr(self, 'analysis_mode_label'):
            mode_display = self.llm_analyzer.get_mode_display()
            self.analysis_mode_label.setText(f"当前模式:\n{mode_display}")
    
    def on_force_offline_changed(self, state):
        is_checked = state == Qt.Checked
        self.llm_analyzer.set_force_offline(is_checked)
        self.update_analysis_mode_display()
        if is_checked:
            self.status_bar.showMessage("已切换到离线规则分析模式")
        else:
            self.status_bar.showMessage("已切换到API智能分析模式")
    
    def show_about(self):
        QMessageBox.about(
            self,
            "关于",
            "日志排查工具 v1.1\n\n"
            "功能:\n"
            "- 支持多日志文件合并查看\n"
            "- 按时间线排序显示\n"
            "- 按日志级别和文件筛选\n"
            "- 错误快速定位\n"
            "- 智能分析错误原因\n\n"
            "分析模式:\n"
            "📘 离线规则分析（默认）- 内置18+常见错误类型规则库\n"
            "🚀 API智能分析（可选）- 配置 DeepSeek API Key 启用\n\n"
            "离线规则支持:\n"
            "• 内存错误 (OutOfMemoryError)\n"
            "• 空指针异常 (NullPointerException)\n"
            "• 数据库连接错误\n"
            "• SQL执行错误\n"
            "• 索引越界错误\n"
            "• 类型转换错误\n"
            "• IO/文件错误\n"
            "• 超时错误\n"
            "• 权限错误\n"
            "• 并发修改错误\n"
            "• 栈溢出错误\n"
            "• 类加载错误\n"
            "• 以及更多常见异常类型..."
        )


def main():
    app = QApplication(sys.argv)
    app.setStyle('Fusion')
    
    window = LogAnalyzerWindow()
    window.show()
    
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
