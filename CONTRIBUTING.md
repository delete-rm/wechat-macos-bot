# 贡献指南

## 开发环境

- macOS Apple Silicon；
- Python 3.9+，测试不需要安装 `frida`/`Pillow`；
- Node 22.12+（只改 DSH 插件时需要）。

## 提交前

```bash
python3 -m unittest discover -s tests -v
node --test tests/*.test.mjs dsh-onebot-control/*.test.mjs
python3 tools/check_release.py
```

不要提交 `bot_config.json`、`.env`、`transcript/`、`image_store/`、
`schedules.json`、`control_inbox/`、日志、模型权重、微信安装包或任何真实
wxid。测试数据请用临时目录和 `wxid_sample` 形式的占位符。

## 代码约定

- 保持现有标准库优先的风格，不引入不必要的大依赖；
- 控制接口的输入校验、错误码和审计信息要一起改；
- 修改发送链路时补对应的纯逻辑单测，不需要启动微信；
- 文档中的命令要在干净 clone 上可执行，路径不要假设作者本机布局。

## 许可证

提交即表示你同意以 GPL-3.0 授权你的贡献。第三方代码必须保留原许可证与
来源说明，并在 `NOTICE` 中登记。
