# 浏览器导入格式验证（全部为虚构账号）

日期：2026-12-01。

## Firefox

`firefox_official_export_fictional.csv` 由 Mozilla 官方 `LoginExport.sys.mjs` 的 `exportAsCSV` 实际生成：在隔离的 Node VM 中传入三个虚构 login 对象，IOUtils.writeUTF8 仅截获生成字符串。没有读取浏览器配置或用户密码。

- 官方来源：https://hg.mozilla.org/mozilla-central/raw-file/tip/toolkit/components/passwordmgr/LoginExport.sys.mjs
- 本次取得源码的 SHA-256：`2740e7d3af39d4022b74374ebca2017b90920d65e74bd638cf7c7191dde9fd61`
- 源码列顺序：url、username、password、httpRealm、formActionOrigin、guid、timeCreated、timeLastUsed、timePasswordChanged。
- 覆盖逗号、双引号、字段内换行、中文、密码首尾空格，以及同网址同用户名但不同 httpRealm 的记录。httpRealm 和 formActionOrigin 保留到备注；GUID 和原始时间明确不导入。
- 验证官方导出函数与本应用解析链路，不等同于完整 Firefox 安装版界面自动化。

## Chrome / Edge

`chrome_edge_common_fictional.csv` 使用 name、url、username、password 通用列，账号数据完全虚构。Chrome 四列格式另与 Mozilla 官方导入回归测试 `test_import_from_chrome_csv` 的列结构核对。

- 参考：https://hg.mozilla.org/mozilla-central/raw-file/tip/toolkit/components/passwordmgr/test/unit/test_module_LoginCSVImport.js
- 本次取得源码的 SHA-256：`cc11f737d0c7c8754ef0eadfc698bfc35f084cc828900117720ac45d96c88ef5`
- 另覆盖可选 note / notes、UTF-8 BOM、引号、换行、空白表头和未知列。
- Chromium 自身源码下载受网络连接错误阻碍；Edge 未取得独立实机导出样本。因此只确认上述列结构兼容，不宣称全部 Chrome / Edge 版本或真实安装版导出流程均已验证。实际导入仍显示映射与预览，不自动提交。

本目录仅保存虚构 CSV 数据，不保存上游实现代码或任何真实浏览器数据。
