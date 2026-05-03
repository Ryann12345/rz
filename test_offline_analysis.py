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

from log_analyzer_app import RuleBasedAnalyzer, LLMAnalyzer

def test_rule_based_analyzer():
    print("=" * 60)
    print("测试离线规则分析引擎")
    print("=" * 60)
    
    analyzer = RuleBasedAnalyzer()
    
    test_cases = [
        {
            "name": "空指针异常测试",
            "error_message": "java.lang.NullPointerException: Cannot invoke \"String.length()\" because \"userName\" is null",
            "context_before": """2026-05-02 09:00:00 [INFO] 用户登录请求 - username: admin@example.com
2026-05-02 09:00:02 [INFO] 密码验证成功 - user_id: 1
2026-05-02 09:00:05 [INFO] 生成JWT令牌 - 有效期: 2小时""",
            "context_after": """2026-05-02 09:20:00 [ERROR] 	at com.example.service.UserService.validateUser(UserService.java:89)
2026-05-02 09:20:00 [ERROR] 	at com.example.controller.UserController.getUser(UserController.java:45)
2026-05-02 09:20:05 [WARN] 请求处理异常 - 返回 500 Internal Server Error"""
        },
        {
            "name": "内存溢出测试",
            "error_message": "java.lang.OutOfMemoryError: Java heap space",
            "context_before": """2026-05-02 08:20:00 [INFO] 批量数据导入任务开始 - 批次: BATCH-20241201-001
2026-05-02 08:35:30 [WARN] JVM堆内存使用率已达 85% - 建议关注
2026-05-02 08:40:00 [DEBUG] 已处理 40000 条记录""",
            "context_after": """2026-05-02 08:42:15 [ERROR] 	at java.base/java.util.Arrays.copyOf(Arrays.java:3537)
2026-05-02 08:42:15 [ERROR] 	at java.base/java.util.ArrayList.ensureCapacity(ArrayList.java:251)
2026-05-02 08:42:20 [CRITICAL] 批量导入任务异常终止"""
        },
        {
            "name": "数据库连接错误测试",
            "error_message": "com.mysql.cj.jdbc.exceptions.CommunicationsException: Communications link failure",
            "context_before": """2026-05-02 08:12:00 [INFO] 订单服务处理请求 - order_id: ORD-2024-001234
2026-05-02 08:12:02 [DEBUG] 验证用户权限 - user_id: 5001, role: VIP
2026-05-02 08:12:05 [INFO] 查询商品库存 - product_id: SKU-8823""",
            "context_after": """2026-05-02 08:12:08 [ERROR] Caused by: java.net.SocketTimeoutException: connect timed out
2026-05-02 08:12:08 [ERROR] 	at java.base/java.net.PlainSocketImpl.socketConnect(Native Method)
2026-05-02 08:12:10 [WARN] 订单处理失败，进入重试队列"""
        },
        {
            "name": "SQL错误测试",
            "error_message": "java.sql.SQLSyntaxErrorException: You have an error in your SQL syntax",
            "context_before": """2026-05-02 10:00:00 [INFO] 执行用户查询
2026-05-02 10:00:01 [DEBUG] Building SQL: SELECT * FROM users WHE""",
            "context_after": """2026-05-02 10:00:02 [ERROR] 	check the manual that corresponds to your MySQL server version
2026-05-02 10:00:02 [WARN] 查询执行失败"""
        },
        {
            "name": "通用错误测试",
            "error_message": "Some unknown error occurred during processing",
            "context_before": """2026-05-02 11:00:00 [INFO] 开始处理任务""",
            "context_after": """2026-05-02 11:00:05 [ERROR] 处理失败"""
        }
    ]
    
    for i, test_case in enumerate(test_cases, 1):
        print(f"\n{'='*60}")
        print(f"测试用例 {i}: {test_case['name']}")
        print("=" * 60)
        
        result = analyzer.analyze(
            test_case['error_message'],
            test_case['context_before'],
            test_case['context_after']
        )
        
        print(f"\n【错误摘要】")
        print(result['summary'])
        
        print(f"\n【可能原因】")
        print(result['possible_causes'])
        
        print(f"\n【处理建议】")
        print(result['suggestions'])
        
        print(f"\n分析模式: {result.get('mode', 'unknown')}")
    
    print("\n" + "=" * 60)
    print("测试 LLMAnalyzer 离线模式")
    print("=" * 60)
    
    llm_analyzer = LLMAnalyzer()
    print(f"API配置状态: {llm_analyzer.is_api_configured()}")
    print(f"分析模式: {llm_analyzer.get_analysis_mode()}")
    print(f"模式显示: {llm_analyzer.get_mode_display()}")
    
    result = llm_analyzer.analyze_error(
        "java.lang.NullPointerException: test",
        "",
        ""
    )
    print(f"\n离线分析结果模式: {result.get('mode', 'unknown')}")
    print(f"摘要: {result['summary'][:100]}...")
    
    print("\n" + "=" * 60)
    print("所有测试完成!")
    print("=" * 60)

if __name__ == "__main__":
    test_rule_based_analyzer()
