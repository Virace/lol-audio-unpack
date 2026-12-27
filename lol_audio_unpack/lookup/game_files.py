"""把已验证的 GAME 和可选的 LCU 映射到只读客户端目录，不实现本机路径协议。"""

import re
from bisect import bisect_left
from dataclasses import dataclass
from fnmatch import fnmatchcase
from secrets import token_hex

from ..messages import known_error_code


class GameFiles:
    """两个角色分目录挂载。每个文件通过所属清单的区间窗口读取。"""

    def __init__(
        self,
        identity,
        builds,
        files,
        open_window,
        *,
        prefetch,
        assets=(),
        media=None,
        check_cancelled=None,
    ):
        self.identity = identity
        # 同一组文件再次检测也有独立的分片来源。列表凭据只在当前读取会话内有效。
        self.session = token_hex(16)
        self.builds = builds
        self.open_window = open_window
        self.prefetch = prefetch
        self.media = media
        self.check_cancelled = check_cancelled
        # 仅在清单会话核实来源与英雄名单后绑定，随这棵树失效。
        self.supplement = None
        self.supplement_stamp = None
        self.supplement_retry = False
        self.files = {}
        self.children = {"": set()}
        self.has_metadata = bool(assets)
        for file in files:
            self._mount("Game/" + file.name, file)
        for file in assets:
            name = file.name.rsplit("/", 1)[-1]
            self._mount("Plugins/rcp-be-lol-game-data/" + name, file)
        # 挂载结束后目录不再变化，排序一次供枚举和按前缀查找共用。
        self.children = {path: sorted(names) for path, names in self.children.items()}

    def _mount(self, path, file):
        directory = ""
        for part in path.split("/"):
            self.children.setdefault(directory, set()).add(part)
            directory = f"{directory}/{part}" if directory else part
        self.files[path] = file

    @property
    def root(self):
        return GamePath(self, "")


@dataclass(frozen=True, slots=True, order=True)
class GamePath:
    """引用同一棵树的节点。稳定身份可写入归档，读取句柄只在当前操作内有效。"""

    tree: GameFiles
    path: str

    def __str__(self):
        return self.tree.identity + ("/" + self.path if self.path else "")

    def __truediv__(self, child):
        return GamePath(self.tree, self.path + "/" + child if self.path else child)

    @property
    def name(self):
        return self.path.rpartition("/")[2]

    def resolve(self):
        return self

    def is_relative_to(self, other):
        return self.tree is other.tree and (
            self.path == other.path or self.path.startswith(other.path + "/")
        )

    def is_file(self):
        return self.path in self.tree.files

    def is_dir(self):
        return self.path in self.tree.children

    def iterdir(self):
        for name in self.tree.children.get(self.path, ()):
            yield self / name

    def glob(self, pattern):
        # 同一目录包含全体英雄的各地区包。只在首个通配符之前的固定前缀内匹配。
        names = self.tree.children.get(self.path, ())
        prefix = re.split(r"[*?\[]", pattern, maxsplit=1)[0]
        for index in range(bisect_left(names, prefix), len(names)):
            name = names[index]
            if not name.startswith(prefix):
                break
            if fnmatchcase(name, pattern):
                yield self / name

    def stamp(self):
        if file := self.tree.files.get(self.path):
            return self.tree.identity, file.id, file.size
        if self.is_dir():
            return self.tree.identity, self.path
        return None

    def open_window(self, stack):
        return self.tree.open_window(stack, self.tree.files[self.path])

    def prefetch(self, ranges):
        """批量准备同一文件中已选区间的分片，不替代 WAD 条目读取。"""
        try:
            self.tree.prefetch(self.tree.files[self.path], ranges)
        except ValueError as exc:
            if self.tree.check_cancelled:
                self.tree.check_cancelled()
            # 传输层记住本次失败的范围，由实际依赖这些片的条目各自报告。
            if known_error_code(exc) != "unavailable":
                raise
