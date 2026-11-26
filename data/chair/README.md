# 椅子资产

阶段 A、B、C 共用 `zminify_bentwood_v1`。这是本项目在 Blender 5.2.3 LTS 中原创生成的弯木扶手椅，共 39,456 个三角面。八件都是各自封闭的三角网格。部件以米为单位共用世界坐标，`+Y` 朝前、`+Z` 向上，左右以坐在椅子上时的方向为准。扶手、座面、靠背和椅腿的连接处保留少量装配交叠。

- [可编辑的 Blender 工程](chair.blend)
- [整椅预览](chair_preview.png)
- [资产清单](asset_manifest.json)，记录各件面数、包围盒、SHA-256 与装配检查
- [Blender 生成脚本](../../scripts/build_chair.py)

| 实体 | 文件名 |
| --- | --- |
| 椅背 | `back.ply` |
| 座面 | `seat.ply` |
| 左扶手 | `arm_left.ply` |
| 右扶手 | `arm_right.ply` |
| 左前腿 | `leg_front_left.ply` |
| 右前腿 | `leg_front_right.ply` |
| 左后腿 | `leg_rear_left.ply` |
| 右后腿 | `leg_rear_right.ply` |

阶段 A 取以上左扶手，共 9,040 面。两档低模保存在实验运行目录。复现资产时，可用 Blender 的后台模式执行脚本并把 `--out` 指向独立目录。数据格式详见[数据契约](../../docs/data-contract.md)。

```powershell
blender -b --factory-startup --python-exit-code 1 -P scripts/build_chair.py -- --out runs/rebuilt-chair
```

如果没有在 PATH 中配置 Blender，请使用已安装的 Blender 可执行文件的完整路径。
