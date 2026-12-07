# 代码签名、SmartScreen 与杀毒软件评估

状态：2026-12-06。P4 安装包当前未签名；本机没有受信任的代码签名证书，因此没有做签名后的 SmartScreen 或杀毒软件实测。本文记录风险、已有能力和发布前门槛。

## 1. 当前能力

- scripts/release/build-local-bundle.ps1 支持 -Sign、-SignCertificate、-SignPassword，使用 signtool 对安装包/可执行文件签名。
- install-local.ps1 和 update-local.ps1 支持 -RequireSignature；开启后拒绝未签名或签名无效的包。
- release harness 已覆盖“未签名包在 -RequireSignature 下被拒绝”，未覆盖真实证书和时间戳服务器。
- 构建输出固定 SHA-256；发布说明应同时公布 zip 摘要。

## 2. 未签名发布的风险

- Windows SmartScreen 对未知发布者的下载显示“Windows 已保护你的电脑”，需要“仍要运行”；这会显著降低首次安装转化率。
- 浏览器下载可能提示“不常下载”，企业终端可能直接阻止。
- 杀毒软件可能因以下特征误报：PowerShell 启动器（launcher.ps1）、自解压/压缩包内包含 Java runtime 与 Audiveris JAR、安装过程写 HKCU 和 Start Menu、更新时替换 junction。
- 未签名无法证明发布者身份，用户无法区分官方包和篡改包；仅靠 SHA-256 需要用户从可信渠道核对。

## 3. 建议方案

1. 正式发行使用 Authenticode 代码签名：OV/EV 证书或 Azure Trusted Signing；签名对象至少包括安装器、launcher、API/Worker/Agent 可执行文件和随包脚本（如采用）。
2. 使用 RFC 3161 时间戳，保证证书过期后已发布版本仍可验证。
3. 在 CI 中执行 signtool verify /pa /all，签名失败即阻断发布。
4. 发布页同时提供 zip SHA-256、版本号、发布说明和签名证书指纹。
5. 首次公开发布前，把安装包提交 Microsoft Defender/SmartScreen 和主流杀毒厂商做误报申诉，并保留回执。
6. 未取得证书前，只把构建标记为内部/测试版，不宣称“已验证签名”或“已通过 SmartScreen”。

## 4. 验证命令

```powershell
Get-AuthenticodeSignature .\MusicRecognition-0.1.0-win-x64.zip
signtool verify /pa /all .\MusicRecognition-0.1.0-win-x64.zip
Get-FileHash .\MusicRecognition-0.1.0-win-x64.zip -Algorithm SHA256
```

SmartScreen 需要在真实 Windows 10/11 上从浏览器下载并首次运行，记录是否出现“未知发布者”、拦截级别和绕过步骤；本机测试不能替代。

## 5. 结论

代码签名是公开发布门槛，不是当前已完成项。P5 的“评估”已完成：能力、风险、建议和验证步骤已记录；证书申请、签名包、SmartScreen 实测和杀毒误报申诉仍需发行者执行。