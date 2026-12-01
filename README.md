# 素埠碑字坊·石刻刻工交版

基础设施 / 数据库 · MySQL JSON_TABLE 嵌套关系化与序位 · 小型纯后端服务

素埠碑字坊 7 人刻工班把每块门楣的字格和试刻笔次从平板导出，复核员按原序将最终刻深交检。旧表格会把空字格和未测笔次写成零，把重复字格号合并，并将手改后的标注顺序覆盖。门楣安装岗需要一份可还原原序、可定位缺测的交版单。

## 模块

1. 门楣嵌套记录录入
2. 字格和试刻序位展开
3. 刻深与空格复核
4. 交版清单
5. 旧 JSON 存法到关系化序位存法的逐批迁移

## 核心机制

MySQL JSON_TABLE 用两层 NESTED PATH 与 FOR ORDINALITY 展开，Python 精确复算结果并按交版策略指出各字格最后一次有刻深的试刻。

字格号可复用，身份由门楣号和字格序位组成。刻深以微米存储。NULL 刻深代表未测，字格无试刻时仍导出占位行。

### 存法迁移

旧存法把整批嵌套 JSON 存在 `input_batches.payload`；新存法把门楣、字格、试刻拆入
`relational_lintels / relational_glyphs / relational_attempts` 三层序位表，身份由
`(source_id, 各级序位)` 自然键确定。规则：

- **新批次直接用新存法**：由 `BATCH_STORAGE`（默认 `relational`）控制，登记即写关系表，不再落整块 JSON。
- **旧批次逐批迁移、刻工照常录入**：worker 每轮把未建台账的旧批次幂等排队，迁移与复核在同一循环互不阻塞。
- **对账无误才整批切换**：关系行还原的展开序列与嵌套底稿的 Python 基准逐行比对（含空位占位、零刻深 `0` 与未测 `NULL` 的区分），通过后在同一事务内切批次读取来源；任何一笔对不上，该批次留在旧存法、台账记为 `mismatch` 并保留差异说明，照旧出交版清单，其他批次继续搬运。
- **复核认底稿**：run 入队时绑定 `input_sources` 中的一份底稿，worker 始终按该底稿的存法计算；批次中途切换存法不影响已排队的复核。
- **旧底稿延迟清理**：引用某份旧底稿的复核全部进入终态后，底稿才从 `active` 转 `retirable`；管理员显式调用清理接口才清空 JSON 并留 `purged` 墓碑，关系化底稿不受影响。
- **中断可重试且不重复入库**：迁移任务带认领租约，关系行按自然键幂等写入；崩溃事务整体回滚，重试不产生重复行。

迁移台账状态：`pending → running → switched / mismatch`，技术故障释放回 `pending`，租约连续过期达到上限转 `failed`。

| 接口 | 角色 | 用途 |
|---|---|---|
| `GET /api/migrations` | admin | 查看逐批迁移台账与对账差异 |
| `POST /api/migrations/queue` | admin | 手动把剩余旧批次排进迁移队列（幂等） |
| `POST /api/migrations/{source_id}/retry` | admin | 人工重试对账失败的批次 |
| `POST /api/migrations/purge` | admin | 清理所有可退役的旧底稿 |

## 测试

无容器环境下测试用 SQLite 内存库与桩 Redis 运行（MySQL 专属的 `JSON_TABLE` 展开在非 MySQL
方言下回退到等价的 Python 序位展开，序位规则一致）：

```bash
cd backend && python3 -m pytest tests -q
```

## 启动

```bash
cp .env.example .env
docker compose up --build -d --wait
docker compose exec -T backend python -m scripts.seed_demo
```

API 网关 `http://127.0.0.1:18271`。直接后端端口为 `19271`，数据库端口为 `17771`。
查看 `/health`、`/api/profile` 和 `/openapi.json`。各端口默认仅监听本地回环地址。

| 服务 | 职责 |
|---|---|
| gateway | NGINX API 反向代理 |
| backend | Python 3.11、FastAPI、Pydantic、SQLAlchemy |
| worker | SQL 持久队列、业务执行、运行证据与逐批存法迁移 |
| db | MySQL 8.0 / 输入、任务、证据和审计 |
| redis | Worker 心跳与依赖健康 |

## 演示权限

三个账户共用本地演示密码 `Xuzhe-lab-2026`。关闭 `SEED_DEMO` 后启动时跳过演示种子。
如需接入其他客户端，使用实际配置覆盖示例签名密钥及数据库口令。

| 账户 | 能力 |
|---|---|
| `viewer@demo.local` | 读取输入、任务和下载已完成证据 |
| `operator@demo.local` | 读取并提交输入和执行任务 |
| `admin@demo.local` | 以上权限及读取审计记录 |

## 业务交班剧本

1. 访问 `http://127.0.0.1:18271/health`，确认数据库与 worker 就绪。
2. POST `/api/auth/login` 取得操作员 JWT。随后的鉴权请求使用 `Authorization: Bearer <access_token>`。
3. GET `/api/batches` 获取交班样本 ID，再 GET `/api/batches/{id}` 读取输入和校验和。
4. POST `/api/batches` 保存这次交班快照，请求示例如下。
5. POST `/api/runs` 携带 `{"input_id":"<新批次 ID>"}` 创建后台执行。
6. GET `/api/runs/{id}` 直到状态为 `succeeded`。DOOR-22 有两个 G5 字格，按位置分别留存。复核第一个试刻用第 1 次 240 µm，第二个用第 2 次 160 µm，并保留无试刻和无字格占位。
7. GET `/api/runs/{id}/export` 下载 JSON。管理员可以从 `/api/audit` 查到创建、排队和完成记录。

```json
{
  "label": "交班验证",
  "data": {
    "lintels": [
      {
        "lintel": "DOOR-22",
        "glyphs": [
          {
            "glyph": "G5",
            "attempts": [
              {
                "bit": "FINE",
                "depth_um": 240
              },
              {
                "bit": "FINE",
                "depth_um": null
              }
            ]
          },
          {
            "glyph": "G5",
            "attempts": [
              {
                "bit": "WIDE",
                "depth_um": 190
              },
              {
                "bit": "FINE",
                "depth_um": 160
              }
            ]
          },
          {
            "glyph": "G6",
            "attempts": []
          }
        ]
      },
      {
        "lintel": "DOOR-24",
        "glyphs": []
      }
    ],
    "min_depth_um": 200
  }
}
```

## 目录与配置

- `backend/src/domain/` 包含业务规格、输入、样本和机制实现。
- `backend/src/routes/`、`services/`、`repositories/` 对应接口、执行和存取。
- `backend/src/models.py` 定义用户、批次、任务、运行证据与审计表。
- `backend/src/constants.py` 和 OpenAPI 定义角色与运行状态。任务状态依次为 queued、running、succeeded 或 failed。
- `.env.example` 包含回环端口、数据库驱动、Redis 地址、JWT 与 seed 配置。
- 开发时可以用 `docker compose up -d --build backend worker` 单独迭代 Python 服务。BI 或其他下游可读取导出的 JSON。
- 停止并清除本次演示数据使用 `docker compose down -v --remove-orphans`。

## 许可证

本批项目使用 MIT License，见 LICENSE。
