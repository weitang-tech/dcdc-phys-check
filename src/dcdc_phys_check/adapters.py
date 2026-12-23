"""工程加载器注册点（可插拔适配层协议）。

公开仓只留协议与注册表，**不内置**任何 EDA dump 解析后端：

- 适配侧（私有仓或第三方适配包）在初始化时调用
  :func:`register_project_loader` 注册一个 ``load(project) -> board`` 后端；
- 公开仓默认注册表为空，给 ``--project`` 时抛 :class:`BackendNotAvailableError`，
  由 CLI 转成可读报错，不抛栈；
- 新增 EDA（如 KiCad）只需在适配侧新增后端并注册，内核、CLI 骨架与出口不改。

board 必须是归一化板模型 dict（``components`` / ``lines`` / ``vias`` / ``pours``），
与 ``--in`` case 文件里的 ``board`` 同构；本模块不规定工程文件 / dump 内部字段。
"""
from __future__ import annotations

from typing import Any, Callable, Dict, Optional

#: 工程后端：给定工程路径 / uuid，返回归一化 board dict。
ProjectLoader = Callable[[str], Dict[str, Any]]

_PROJECT_LOADERS: Dict[str, ProjectLoader] = {}


class BackendNotAvailableError(RuntimeError):
    """公开仓未注册任何 EDA 工程后端时抛出。"""


def register_project_loader(name: str, loader: ProjectLoader) -> None:
    """注册一个工程加载后端。``name`` 为后端标识（如 ``"local"``）。"""
    if not callable(loader):
        raise TypeError("工程后端必须是 callable：load(project) -> board dict")
    _PROJECT_LOADERS[name] = loader


def available_backends() -> list:
    """已注册后端标识列表（顺序为注册先后）。"""
    return list(_PROJECT_LOADERS)


def load_project(project: str, backend: Optional[str] = None) -> Dict[str, Any]:
    """按已注册后端把工程路径 / uuid 转成归一化 board dict。

    ``backend`` 指定后端标识；缺省取第一个已注册后端。注册表为空时抛
    :class:`BackendNotAvailableError`。后端返回值不是 dict 时抛 ``RuntimeError``。
    """
    if not _PROJECT_LOADERS:
        raise BackendNotAvailableError(
            "未安装 EDA 适配后端：公开仓只提供工程入口骨架，"
            "工程加载后端需由适配侧注册")
    if backend is not None:
        if backend not in _PROJECT_LOADERS:
            raise RuntimeError(f"未注册的工程后端：{backend}（可用：{available_backends()}）")
        loader = _PROJECT_LOADERS[backend]
    else:
        loader = next(iter(_PROJECT_LOADERS.values()))
    board = loader(project)
    if not isinstance(board, dict):
        raise RuntimeError("工程后端返回值不是归一化 board dict")
    return board
