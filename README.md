# 盐田晒卤结晶台（27-saltbrine）

**所属领域**：其它垂类 · 盐业晒卤结晶与堆坨发运

## 主链路

纳潮池账登记 → 蒸发池卤度采集 → 卤度快照封存 → 结晶出盐分级 → 堆坨入库 → 发运扣坨余盐

## 技术栈

- FastAPI + SQLite（`SALTBRINE_DB`）
- Vue 3 CDN 多页前台（全中文）
- 单服务 Docker，端口 **13140**

## 一键起栈

```bash
cd projects/27-saltbrine
docker compose up -d --build
```

浏览器访问 `http://127.0.0.1:13122/login`

## 本地开发

```bash
pip install -r requirements.txt
set SALTBRINE_DB=data/saltbrine.db
uvicorn app:app --host 127.0.0.1 --port 13140
pytest
```

## 账号

| 账号 | 口令 | 权限 |
|------|------|------|
| salter | brine-demo | 写 |
| viewer | brine-demo | 只读 |

## 空桩

- `backend/refract_stub.py` 外置折光盐度计
- `backend/humidity_stub.py` 滩面湿度仪

未接通时禁止用缓存顶替 live 读数。

## 后端模块

`store` `identity` `mutex` `policy` `tide_flow` `evaporate_flow` `brine_seal_flow` `crystal_flow` `mound_flow` `ship_flow` `refract_stub` `humidity_stub` `chronicle`

## saltbrine-12 跨池卤度快照误绑（本枪口径：钉死甲写法）

事故：盐政抽查见 **A 池快照朱印盖进 B 池册**（编号 `saltbrine-12`），渡板翘起双池停工。
落库正确性口径**只采用甲写法**，不实现乙的影子绑证匣/校正升正第二路：

- 签发正式结晶证前，`backend/bind_compare.py::BindingCompareService.bind_and_issue`
  在**同一事务**内断言「快照主键沿 快照→采集→池账 解析出的池号 == 跨池绑证卡卡面池号」，
  并完成绑证卡条件原子认领与正式证插入；外键断裂/池号不符/双绑/铜牌未摘/拉黑同号
  一律整段回滚，**正式证零增**；失败经独立事务写 `sb_sb12_contention_trace` 争用痕并镜像审计编年。
- `backend/sb12_ops.py`：停工铜牌 `SB12-PLATE-012`（编号与 A/B 池号同窗对读）、
  渡板验收单 `SB12-ACC-012` 双签（缺签禁摘牌、双池写口灰）、A 池朱印冷却倒计时
  （未归零禁翻盖 B 邻池册）、朱印与池号同框留影 SVG。
- `backend/sb12_world.py`：一键夹具 `build_sb12_world(dirty=True)` 铺 A/B 双池链、
  4 张跨池绑证卡、铜牌/验收单/竹简与**双池脏证 + 误串 B 垛号脏坨**；
  命令行 `python -m backend.sb12_world --db /tmp/sb12.db`。
- 职责边界：`brine_seal_flow` 只提供快照主键（`sb_brine_seal` 无池号列）；
  `tide_flow` 只见证池锁态并对锁定池拒写，不替绑证放行；
  `mounds` 页只读核对错证串垛（不入库）；`evaporate` 页只出旁证条（不采点）；
  错证作废走 `POST /api/sb12/certs/blacklist` 整证号拉黑，当日不可再签同号。
- 五页均已联改：`ponds`（铜牌横幅/验收单与冷却备注/朱砂竹简翻盖）、
  `crystal`（铜牌闸门 + 签发钮灰态 + 卡对照红绿 + 留影 + 拉黑处置）、
  `seal`（快照主键列与边界告示）、`mounds`（串垛核对）、`evaporate`（旁证条）。

测试与并发脚本（TDD：先红后绿）：

```bash
pytest tests/sb_f12_cross_bind_jia.py tests/sb_f12_bind_ui_yi.py tests/sb_f12_bind_race.py -q
pytest -q                      # pytest.ini 已收录 sb_f12_*.py，全量 23 测
python race_sb_f12_bind_cross_pond.py   # 真实 uvicorn + 并发双请求，收口 RACE_SB12_RESULT=GUARDED
```

关键 API：`GET /api/sb12/ops/status`、`GET /api/sb12/cards`、`POST /api/sb12/bind-issue`、
`POST /api/sb12/acceptance/sign`、`POST /api/sb12/plate/remove`、`POST /api/sb12/slips/flip`、
`POST /api/sb12/certs/blacklist`、`GET /api/sb12/mound-crosscheck`、
`GET /api/sb12/cert-corroboration`、`GET /api/sb12/inspection-photo/{card_no}`、
`GET /api/chronicle/contention`。