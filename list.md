# Quant_Data 依赖清单

## 1. 环境基准

- 推荐 Python：**3.12**
- 操作系统：Windows 10/11（当前项目开发环境）
- 安装方式：在 Quant_Data 项目根目录执行 `python -m pip install -r requirements.txt`

本清单依据当前迁移包中的核心模块及 `archive/legacy_reference/` 两个历史参考脚本的静态导入和文件读写调用整理。它是项目直接依赖清单，不是 AKShare 全部传递依赖的展开锁定文件。

## 2. 运行时直接依赖

| PyPI 包名 | 导入名称 | 用途 | 纳入原因 |
|---|---|---|---|
| `akshare==1.20.70` | `akshare` | A股行情、证券基本信息及交易日历等外部数据接口 | `collector.py`、`database.py`、`universe.py`、`trading_calendar_collector.py` 直接使用 |
| `pandas>=2.2,<3.0` | `pandas` | DataFrame 数据处理、CSV/Parquet 读写 | 核心采集、清洗、验证、转换和数据库模块直接使用 |
| `numpy>=1.26,<2.3` | `numpy` | 数值计算、缺失值和异常值处理 | `pipeline.py`、`validator.py`、`qlib_converter.py` 等直接使用 |
| `pyarrow>=14,<24` | `pyarrow` | Parquet 文件读写引擎 | 核心代码通过 pandas 的 `read_parquet()`、`to_parquet()` 读写 Parquet |
| `duckdb>=1.1,<2.0` | `duckdb` | 本地分析型数据库及 SQL 查询 | `database.py`、`cleaner.py`、`validator.py`、`trading_calendar_collector.py`、`qlib_config_exporter.py` 直接使用 |

版本范围用于控制主要依赖的兼容边界，并非表示这些版本组合已经在本机完成集成测试。`akshare` 暂时沿用原项目明确使用的 `1.20.70` 版本。

## 3. Python 标准库（无需 pip 安装）

核心代码还使用以下标准库模块，它们随 Python 一起提供：

- `argparse`
- `collections`
- `dataclasses`
- `datetime`
- `hashlib`
- `json`
- `os`
- `pathlib`
- `re`
- `shutil`
- `tempfile`
- `time`
- `traceback`
- `typing`

不要把这些模块写入 `requirements.txt`。

## 4. 不纳入当前运行时依赖的包

- `tqdm`：旧版 `requirements.txt` 中存在，但当前迁移的核心模块和两个归档脚本没有直接导入；现阶段不作为必需依赖。
- `qlib`：当前代码负责生成 Qlib 数据格式和配置，并未在核心模块中直接 `import qlib`。只有实际运行下游 Qlib 任务时，才在对应研究环境安装 Qlib。
- `baostock`：本轮未迁移的旧版 `benchmark_collector.py` 才涉及，不属于当前迁移范围。
- `pytest`：当前 `tests/` 为空，本轮没有将测试框架列为运行时依赖。建立测试集时再加入开发依赖。

## 5. 安装步骤

在 PowerShell 中进入项目目录：

```powershell
cd "$env:USERPROFILE\Desktop\Quant_Data"

# 建议使用独立虚拟环境
py -3.12 -m venv .venv

# 激活虚拟环境
.\.venv\Scripts\Activate.ps1

# 更新 pip
python -m pip install --upgrade pip

# 安装项目直接依赖
python -m pip install -r requirements.txt
```

## 6. 安装后验证

```powershell
python -c "import akshare, pandas, numpy, pyarrow, duckdb; print('akshare', akshare.__version__); print('pandas', pandas.__version__); print('numpy', numpy.__version__); print('pyarrow', pyarrow.__version__); print('duckdb', duckdb.__version__)"
```

再执行核心模块导入检查：

```powershell
python -c "import config, database, universe, collector, trading_calendar_collector, validator, cleaner, pipeline_registry, qlib_converter, qlib_config_exporter, pipeline; print('Core imports: PASS')"
```

以上检查只能确认包安装和模块导入成功，不能替代真实数据接口、数据库读写、Parquet 转换及完整流水线测试。

## 7. 当前依赖边界

本清单覆盖：

- Quant_Data 根目录现有 11 个核心 Python 模块；
- `archive/legacy_reference/` 中的两个历史参考脚本。

本清单不覆盖：

- 尚未迁移的 `benchmark_collector.py`；
- 第三方 Qlib 本体；
- 多因子研究项目及其独立依赖；
- 尚未建立的测试、文档构建和开发工具链。

后续新增模块时，应先确认它是否属于 Quant_Data 的核心运行链，再决定是否加入运行时依赖，避免把研究环境和数据基础设施环境混在一起。
