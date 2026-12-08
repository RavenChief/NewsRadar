"""兼容别名（Alias）：写作链历史 import 路径。

架构说明（工具/动作层 ADR-001）：
  写作链（writing_agent、build_daily、gen_script_deep、merge_fetch）历史上
  从顶层模块 ``newsradar_core`` 导入 Ollama / 代理 / 环境变量工具。
  该模块曾与 ``newsreader.core`` 是完全相同的两份拷贝（重复实现坏味道）。

  本文件把 ``newsradar_core`` 直接绑定到 ``newsreader.core`` 模块对象：
  1. 唯一真源（Single Source of Truth）——实现只存在于 newsreader.core；
  2. 写作链既有 ``from newsradar_core import ...`` 零改动；
  3. 历史测试对 ``newsradar_core.urlopen`` 等模块属性的 mock 完全兼容；
  4. 打包只需内置一份实现。

新代码请直接 ``from newsreader.core import ...``。
"""
import sys

from newsreader import core as _core

sys.modules[__name__] = _core
