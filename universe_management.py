"""P05: persistent, auditable security-universe management for Dashboard.

Preset index constituents are fetched live from AKShare. Historical HS300 is
read only from the configured observed-snapshot CSV; no synthetic fallback.
"""
from __future__ import annotations
import csv, json, re, os
from datetime import datetime, timezone, date
from pathlib import Path
from threading import RLock
from uuid import uuid4
from typing import Any

import universe as legacy_universe

PRESETS = {
    "current_all": {"name": "全部 A 股（当前）", "kind": "dynamic", "description": "当前沪深京 A 股证券列表"},
    "sse50": {"name": "上证 50", "kind": "index", "index_code": "000016"},
    "hs300": {"name": "沪深 300（当前）", "kind": "index", "index_code": "000300"},
    "csi500": {"name": "中证 500", "kind": "index", "index_code": "000905"},
    "csi1000": {"name": "中证 1000", "kind": "index", "index_code": "000852"},
    "csi2000": {"name": "中证 2000", "kind": "index", "index_code": "932000"},
    "historical_hs300_union": {"name": "历史沪深 300 成分并集", "kind": "historical", "description": "基于本地历史观测快照文件的并集，不代表精确生效日期"},
}


def _now(): return datetime.now(timezone.utc).isoformat(timespec="seconds")


class UniverseManager:
    def __init__(self, store_path: str | Path | None = None):
        import config
        self.store_path = Path(store_path or (config.PROJECT_ROOT / "Config" / "universes.json")).expanduser().resolve()
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        self._custom: dict[str, dict[str, Any]] = {}
        self._snapshots: dict[str, dict[str, Any]] = {}
        self._load()

    def _load(self):
        if not self.store_path.exists(): return
        try:
            payload=json.loads(self.store_path.read_text(encoding='utf-8'))
            self._custom={x['pool_id']:x for x in payload.get('custom_pools',[]) if isinstance(x,dict) and x.get('pool_id')}
            self._snapshots={x['snapshot_id']:x for x in payload.get('snapshots',[]) if isinstance(x,dict) and x.get('snapshot_id')}
        except (OSError, ValueError, KeyError) as exc:
            raise RuntimeError(f"Cannot load universe store {self.store_path}: {exc}") from exc

    def _persist(self):
        payload={"schema_version":1,"custom_pools":list(self._custom.values()),"snapshots":list(self._snapshots.values())}
        temp=self.store_path.with_name(self.store_path.name+f'.{uuid4().hex}.tmp')
        try:
            temp.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+"\n",encoding='utf-8')
            os.replace(temp,self.store_path)
        finally: temp.unlink(missing_ok=True)

    @staticmethod
    def _normalize(symbols):
        stocks=legacy_universe.get_custom_universe(symbols)
        if not stocks: raise ValueError('股票池不能为空或不包含有效证券代码。')
        invalid=[str(x) for x in symbols if legacy_universe.normalize_symbol(x) is None]
        if invalid: raise ValueError('存在无效证券代码：'+', '.join(invalid[:10]))
        return stocks

    def catalog(self):
        with self._lock:
            custom=[{"pool_id":p['pool_id'],"name":p['name'],"kind":"custom","count":len(p['symbols']),"updated_at":p['updated_at']} for p in self._custom.values()]
        presets=[{"pool_id":k,"name":v['name'],"kind":v['kind'],"description":v.get('description','')} for k,v in PRESETS.items()]
        return {"presets":presets,"custom":custom}

    def resolve(self, pool_id: str, *, persist_snapshot=True):
        if pool_id in PRESETS:
            spec=PRESETS[pool_id]
            if pool_id == 'current_all':
                stocks=legacy_universe.get_current_all(); provider='configured_universe_provider'; as_of=date.today().isoformat()
            elif spec['kind']=='index':
                try: import akshare as ak
                except ImportError as exc: raise RuntimeError('当前指数成分获取需要安装 AKShare。') from exc
                api=getattr(ak,'stock_zh_index_stock_cons',None)
                if not callable(api): raise RuntimeError('当前 AKShare 版本不提供 stock_zh_index_stock_cons，无法获取动态指数成分。')
                try: frame=api(symbol=spec['index_code'])
                except Exception as exc: raise RuntimeError(f"获取{spec['name']}实时成分失败：{exc}") from exc
                if frame is None or frame.empty: raise RuntimeError(f"Provider 返回空成分列表：{spec['name']}。")
                code_col=next((c for c in ('品种代码','代码','成分券代码','证券代码','symbol','code') if c in frame.columns),None)
                name_col=next((c for c in ('品种名称','名称','成分券名称','证券简称','name') if c in frame.columns),None)
                if not code_col: raise RuntimeError(f"{spec['name']}成分返回缺少代码列：{list(frame.columns)}")
                stocks=legacy_universe.deduplicate_stocks([legacy_universe.make_stock(legacy_universe.normalize_symbol(r[code_col]),r[name_col] if name_col else '') for _,r in frame.iterrows() if legacy_universe.normalize_symbol(r[code_col])])
                if not stocks: raise RuntimeError(f"{spec['name']}成分解析结果为空。")
                provider=f"akshare.stock_zh_index_stock_cons:{spec['index_code']}"; as_of=date.today().isoformat()
            else:
                import config
                path=Path(config.HS300_CONSTITUENTS_FILE)
                if not path.is_file(): raise FileNotFoundError(f"缺少历史沪深300观测快照文件：{path}。请提供可信历史快照 CSV；系统不会用当前成分代替历史并集。")
                from providers.universe.csv import CSVUniverseProvider
                records=CSVUniverseProvider(path=path).get_universe('historical_hs300')
                stocks=legacy_universe.deduplicate_stocks([{"symbol":r.symbol,"name":r.name,"exchange":r.exchange,**r.extra} for r in records])
                if not stocks: raise RuntimeError('历史沪深300快照文件未解析出有效证券。')
                provider=f'csv:{path.name}'; as_of=None
            name=spec['name']; kind=spec['kind']
        else:
            with self._lock:
                pool=self._custom.get(pool_id)
                if not pool: raise KeyError(f'未知股票池：{pool_id}')
                stocks=[dict(x) for x in pool['symbols']]
                name=pool['name']; kind='custom'; provider='local_custom_pool'; as_of=None
        snapshot={"snapshot_id":uuid4().hex,"pool_id":pool_id,"pool_name":name,"pool_kind":kind,"provider":provider,"as_of":as_of,"created_at":_now(),"symbols":stocks,"symbols_count":len(stocks)}
        if persist_snapshot:
            with self._lock:
                self._snapshots[snapshot['snapshot_id']]=snapshot
                self._persist()
        return snapshot

    def create_custom(self, name, symbols):
        name=str(name).strip()
        if not name or len(name)>120: raise ValueError('股票池名称不能为空且不能超过120个字符。')
        stocks=self._normalize(symbols); now=_now(); pool_id='custom_'+uuid4().hex[:16]
        record={"pool_id":pool_id,"name":name,"symbols":stocks,"created_at":now,"updated_at":now}
        with self._lock: self._custom[pool_id]=record; self._persist()
        return {k:v for k,v in record.items() if k!='symbols'} | {"count":len(stocks)}

    def get_custom(self, pool_id):
        with self._lock:
            if pool_id not in self._custom: raise KeyError(pool_id)
            return dict(self._custom[pool_id])

    def update_custom(self, pool_id, *, name=None, symbols=None):
        with self._lock:
            if pool_id not in self._custom: raise KeyError(pool_id)
            record=self._custom[pool_id]
            if name is not None:
                name=str(name).strip()
                if not name or len(name)>120: raise ValueError('股票池名称不能为空且不能超过120个字符。')
                record['name']=name
            if symbols is not None: record['symbols']=self._normalize(symbols)
            record['updated_at']=_now(); self._persist()
            return {"pool_id":pool_id,"name":record['name'],"count":len(record['symbols']),"updated_at":record['updated_at']}

    def delete_custom(self,pool_id):
        with self._lock:
            if pool_id not in self._custom: raise KeyError(pool_id)
            del self._custom[pool_id]; self._persist()

    def get_snapshot(self,snapshot_id):
        with self._lock:
            if snapshot_id not in self._snapshots: raise KeyError(snapshot_id)
            return dict(self._snapshots[snapshot_id])
