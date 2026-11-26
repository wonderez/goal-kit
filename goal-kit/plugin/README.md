# plugin 形态

同一套东西的插件版。适合放进插件市场，让朋友一条命令装完。

```
plugin/
├── .codebuddy-plugin/plugin.json   只有清单放这里
├── commands/goal.md                → /<插件名>:goal
├── skills/goal/SKILL.md
└── hooks/
    ├── hooks.json                  启用时自动并入用户 hooks
    └── goal_gate.py
```

## 与 install.py 的区别

| | install.py | plugin |
| --- | --- | --- |
| 命令形式 | `/goal` | `/<插件名>:goal`（插件命令带前缀） |
| 生效范围 | 你选 project / user | 启用插件的会话 |
| 依赖 | 无 | 需要插件根目录变量可解析 |

## 未验证项

`hooks.json` 里用 `${CODEBUDDY_PLUGIN_ROOT}` 定位脚本。如果客户端不提供这个变量，钩子会找不到脚本、静默失败（表现为 `used` 不增长）。

判断方法：跑起来后 /goal 干活，看 `GOAL.md` 的 `used` 有没有动。没动就改用：

```bash
python3 install.py --scope project
```

那个路径是明确的，不依赖变量解析。

## 没有的东西

插件形态**不含** `bin/goalkit*` 与 `install.py`——插件由宿主加载，不需要自己装 PATH 入口。
想要 `goalkit` 命令，用 `install.py --scope project|user` 的安装方式。
