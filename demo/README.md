# PaperTrail 公开演示库

这套数据以开放域问答和检索增强生成为主题。论文题录及出处来自公开来源，课题、用户决策、会话过程、日志时间和报告正文均为虚构。演示里的研究计划没有对应的真实实验结果。

打开[在线只读演示](https://inkem.github.io/PaperTrail/)即可浏览笔记、来源会话、课题、报告和归档 PDF。要在本机试改内容，可按下文启动演示库。

`library.sqlite3` 和演示 PDF 随项目分发。先[获取源码](../README.md#获取源码)，再用 Python 3.11 或更高版本从包含 `install.py` 的**仓库根目录**运行下面的命令。可跳过安装器和 Agent 登录。Windows 用户可用 [PowerShell 启动命令](../README.md#先体验演示库)。

```bash
python3 -B papertrail/cli.py --database demo/library.sqlite3 web --port 8768
```

保持终端开启，在浏览器打开终端打印的[演示库地址](http://127.0.0.1:8768/)。浏览结束后按 `Ctrl+C` 停止服务。

从「文献」打开 DPR 或 HotpotQA，在「笔记」看分类和标签，再从「来源会话」回到讨论历程。切换到「关联课题」可从同一篇论文进入多个课题。课题页包含子问题、证据和判断修订，笔记页还可打开跨文献综述。

日志涵盖 2026 年 11 月和 12 月。[总览](http://127.0.0.1:8768/?tab=journal&view=total) 展示待处理、已完成、暂缓和不再跟进的事务；[12 月 7 日所在周](http://127.0.0.1:8768/?tab=journal&view=week&date=2026-12-07) 包含上周新增、本周关闭的事项，以及一段已编辑的报告正文。

要试改标签、归属或事务状态，可以复制数据库后改用副本路径。请一并复制相邻的 `library.sqlite3.files` 目录，保留其中的 PDF 原件。

## 重建初始样本

```bash
python3 -B demo/build.py /tmp/papertrail-public-demo.sqlite3
```

构建脚本生成一份只含题录与虚构记录的初始样本。完整演示包含 PDF 和插图，请使用随仓库附带的数据库及归档目录。[构建脚本](build.py)

## 更新在线演示

在装有 markdown-it-py 的 Python 3.11+ 环境中，从仓库根目录运行以下命令。输出目录须为空或尚未创建。首次构建会下载并校验浏览器运行时，后续构建复用缓存。

```bash
python3 -B demo/export_pages.py /tmp/papertrail-pages
```

演示使用本地版的文献、笔记、课题地图和日志页面。常用页面预先生成，其他检索和筛选通过浏览器中的 Pyodide 与 SQLite 读取公开演示库。编辑入口和写入表单在页面显示前移除，数据库以只读方式打开。

将整个输出目录的内容（含 `.nojekyll`）更新到 `gh-pages` 分支根目录，GitHub Pages 会重新部署。运行时和归档 PDF 都由演示站点提供。

## PDF 归档与插图署名

在相应论文的「详情」中可打开本地 PDF。两张插图均内嵌于笔记，DPR 的表 2 也可从「开放域检索基线综述」进入。

- **HotpotQA**。Zhilin Yang、Peng Qi、Saizheng Zhang、Yoshua Bengio、William W. Cohen、Ruslan Salakhutdinov 和 Christopher D. Manning，EMNLP 2018。截图来自印刷页 2375（PDF 第 7 页）的图 3，展示模型怎样共同训练支持句判别和回答预测。[出版来源](https://aclanthology.org/D18-1259/) · [插图笔记](http://127.0.0.1:8768/?tab=papers&id=4&view=notes&note=18)
- **Dense Passage Retrieval for Open-Domain Question Answering**。Vladimir Karpukhin、Barlas Oğuz、Sewon Min、Patrick Lewis、Ledell Wu、Sergey Edunov、Danqi Chen 和 Wen-tau Yih，EMNLP 2020。截图来自印刷页 6773（PDF 第 5 页）的表 2，展示不同训练设置和候选预算下的检索指标。[出版来源](https://aclanthology.org/2020.emnlp-main.550/) · [插图笔记](http://127.0.0.1:8768/?tab=papers&id=2&view=notes&note=19)

归档的是 ACL Anthology PDF 原件。两张插图从对应页裁切，保留原图表与原注。PDF 原件、裁图及所引作者摘要按 CC BY 4.0 署名。[ACL 版权说明](https://aclanthology.org/faq/copyright/) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)
