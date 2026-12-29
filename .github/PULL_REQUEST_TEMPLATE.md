## 改了什么

<!-- 一句话说清楚，别写「优化」「更新」这种等于没说的 -->

## 为什么改

<!-- 解决了什么场景的问题；如果是规则阈值变更，写明旧值 → 新值 -->

## 自查

- [ ] `python -m unittest discover -s tests -v` 全过
- [ ] `python src/screener.py data/sample_watchlist.csv` 输出合理
- [ ] `python src/backtest.py data/panel_demo.csv` 能跑完
- [ ] 没有提交任何密钥、真实持仓或个人隐私
- [ ] 改了行为的地方，测试跟着改了
