"""mini_repo 核心引擎（摄取管线测试夹具，假数据）。

walker/chunker 用它验证：顶层函数/类各成块、函数体不被切断、
docstring 跟随其符号块。
"""


def greet(name: str) -> str:
    """向指定名字打一声招呼（夹具占位实现）。"""
    greeting = "hello"
    return f"{greeting}, {name}!"


def run_pipeline(steps: list[str]) -> dict:
    """按顺序执行流水线步骤。

    步骤之间互不依赖，逐个执行并收集结果。
    """
    INNER_MAGIC_TOKEN_XYZ = 1  # chunker 断言：此行与 run_pipeline 签名同块
    results = {}
    for step in steps:
        # 每一步都产生一个确定性的假结果
        results[step] = f"done:{step}:{INNER_MAGIC_TOKEN_XYZ}"
    summary = {"total": len(steps), "ok": len(results)}
    return {"results": results, "summary": summary}


class Engine:
    """引擎主体：把 greet 与 run_pipeline 编排起来。

    类体包含多个方法与属性，用于验证类块完整性。
    """

    version = "0.1.0"

    def __init__(self, name: str):
        self.name = name
        self.steps: list[str] = []

    def add_step(self, step: str) -> None:
        # 登记一个步骤（幂等：重复步骤忽略）
        if step not in self.steps:
            self.steps.append(step)

    def run(self) -> dict:
        # 跑完整流水线并返回结果
        header = greet(self.name)
        body = run_pipeline(self.steps)
        return {"header": header, "body": body, "version": self.version}
