"""小红书活动笔记提示词包（feature_code=ops.copy.xiaohongshu）。

模块划分：
- app.config           只读环境变量配置
- app.prompts.rules    纯规则函数（字符/emoji/URL/钩子/费用/承诺判定）
- app.prompts.loader   模板加载器与 front-matter 校验
- app.prompts.postcheck 生成结果后置检查器
- app.services.gateway 模型网关接口桩（对接 S5-GW）
- app.pipeline         模板 + 桩网关 + 检查器的编排
"""

__all__ = ["__version__"]

__version__ = "1.0.0"
