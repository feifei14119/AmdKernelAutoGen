# knowledge：gfx1100 公共资料

本目录存放供 gfx1100 各 prob 引用的手册、已有 skill 等公共资源。
文件直接按资料类型组织，不再嵌套 `gfx1100/`。

| 文件 | 内容 |
|---|---|
| `manual/amd-rdna3-isa.pdf` | RDNA3 Instruction Set Architecture Reference Guide，606 页 |
| `manual/GFX11_Shader_Programming.pdf` | GFX11 Shader Programming Guide，303 页；现有 WMMA claims 引用的手册 |
| [SOURCES.md](SOURCES.md) | 公共资源的来源、版本和使用限制 |

两份手册是不同文档，引用时须保留各自的文件名与页码。
GFX11 编程手册从本机资料归档补入，原文件保留；仅供本地研究，不随 skill 分发。

WMMA 的 `priors.json`、研究用 `SOURCES.md`、`rdna3-sources.md` 和 `manual-review.md`
放在 [wmma_issue/knowledge](../wmma_issue/knowledge/README.md)。
来源文件先查 prob 专属目录，再查本公共目录；配置与打包清单固定使用 prob 专属文件。
本公共登记表不作为 skill 打包清单，也不自动合并到 prob 的登记表。
