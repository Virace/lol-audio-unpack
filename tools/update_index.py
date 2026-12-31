"""将已签名的两个渠道清单保存在独立的快进分支，绝不覆盖发行原件。"""

import os
import tempfile
from hashlib import sha256
from pathlib import Path
from time import sleep

from cnb_transport import CNB, GITHUB, git, references
from workbench_package import ROOT, require

from lol_audio_unpack.updates import manifest, network

REF = "refs/heads/lau-updates"


class Index:
    def __init__(self, site, channel, keys):
        require(
            site in (GITHUB, CNB) and channel in ("stable", "preview"), "清单目标无效"
        )
        self.site = site
        self.remote = GITHUB + ".git" if site == GITHUB else CNB
        self.channel = channel
        self.keys = keys
        self.name = channel + ".json"
        parent = ROOT / ".temp" / "update-index"
        parent.mkdir(parents=True, exist_ok=True)
        self.folder = Path(tempfile.mkdtemp(dir=parent))
        git(self.folder, "init", "--bare")
        self.head = references(self.folder, self.remote, REF).get(REF)
        self.previous = None
        if self.head:
            git(self.folder, "fetch", "--no-tags", "--depth=1", self.remote, REF)
            require(
                self.head == git(self.folder, "rev-parse", "FETCH_HEAD"), "清单已变化"
            )
            self._load()

    def _load(self):
        # 仅读取普通清单文件，不检出分支，不承接来源不明的其他内容。
        tree = git(self.folder, "ls-tree", self.head)
        for line in tree.splitlines():
            meta, name = line.split("\t")
            require(
                meta.startswith("100644 blob ")
                and name in ("stable.json", "preview.json"),
                "更新分支含非清单内容",
            )
            spec = self.head + ":" + name
            size = int(git(self.folder, "cat-file", "-s", spec))
            require(0 < size <= manifest.LIMIT, "清单大小无效")
            raw = git(self.folder, "show", spec).encode() + b"\n"
            require(len(raw) == size, "清单不是签发原文")
            manifest.baseline(raw, self.keys, name.removesuffix(".json"))
            if name == self.name:
                self.previous = raw
        git(self.folder, "read-tree", self.head)

    def publish(self, raw):
        doc = manifest.verify(
            raw, self.keys, channel=self.channel, previous=self.previous
        )
        if raw != self.previous:
            self._append(raw, doc)
        self._read_back(raw)
        print(
            f"{self.site} · {self.channel} {doc['version']} r{doc['revision']} · {sha256(raw).hexdigest()}"
        )

    def _append(self, raw, doc):
        path = self.folder / self.name
        with path.open("xb") as stream:
            stream.write(raw)
        blob = git(self.folder, "hash-object", "-w", str(path))
        git(
            self.folder,
            "update-index",
            "--add",
            "--cacheinfo",
            f"100644,{blob},{self.name}",
        )
        tree = git(self.folder, "write-tree")
        parents = ["-p", self.head] if self.head else []
        commit = git(
            self.folder,
            "-c",
            "user.name=LAU release",
            "-c",
            "user.email=41898282+github-actions[bot]@users.noreply.github.com",
            "commit-tree",
            tree,
            *parents,
            "-m",
            f"{self.channel} {doc['version']} r{doc['revision']}",
        )
        require(
            references(self.folder, self.remote, REF).get(REF) == self.head,
            "发布期间清单已变化，请从新基线重跑",
        )
        if self.site == GITHUB:
            auth = {"github_token": os.environ["GH_TOKEN"]}
        else:
            auth = {"token": os.environ["LAU_CNB_MIRROR_TOKEN"]}
        git(self.folder, "push", self.remote, f"{commit}:{REF}", **auth)
        require(
            references(self.folder, self.remote, REF).get(REF) == commit,
            "清单提交回读失败",
        )

    def _read_back(self, raw):
        root = network.GITHUB if self.site == GITHUB else network.CNB
        url = network.manifest_url(root, self.channel)
        # 原文 CDN 可能暂时保留旧响应。只重试读取，绝不二次提交或改走另一线路。
        for delay in (0, 5, 20, 60, 120, 120):
            sleep(delay)
            try:
                if network.fetch(url) == raw:
                    return
            except OSError, manifest.Missing:
                continue
        raise ValueError(f"匿名回读未取得相同的清单 {url}")
