//! Typed configuration loading. Relative paths resolve against project_root.
use crate::error::{EngineError, Result};
use chrono::NaiveDate;
use serde::{Deserialize, Serialize};
use std::{
    env, fs,
    path::{Path, PathBuf},
};

#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct AppConfig {
    #[serde(default = "default_project")]
    pub project: ProjectConfig,
    #[serde(default = "default_research")]
    pub research: ResearchConfig,
    #[serde(default = "default_sources")]
    pub sources: SourcesConfig,
    #[serde(default = "default_storage")]
    pub storage: StorageConfig,
    #[serde(default = "default_processing")]
    pub processing: ProcessingConfig,
    #[serde(default = "default_exports")]
    pub exports: ExportsConfig,
    #[serde(default = "default_collection")]
    pub collection: CollectionConfig,
    #[serde(skip)]
    pub project_root: PathBuf,
}
#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct ProjectConfig {
    #[serde(default = "project_name")]
    pub name: String,
    #[serde(default = "timezone")]
    pub timezone: String,
}
#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct ResearchConfig {
    #[serde(default = "start_date")]
    pub start_date: String,
    #[serde(default = "end_date")]
    pub end_date: String,
    #[serde(default = "universe")]
    pub default_universe: String,
}
#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct ProviderConfig {
    #[serde(default)]
    pub provider: String,
    #[serde(flatten)]
    pub options: toml::Table,
}
#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct SourcesConfig {
    pub market: ProviderConfig,
    pub universe: ProviderConfig,
    pub calendar: ProviderConfig,
    pub metadata: ProviderConfig,
}
#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct DatabaseConfig {
    #[serde(default = "duckdb")]
    pub backend: String,
    #[serde(default = "db_path")]
    pub path: PathBuf,
}
#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct ParquetConfig {
    #[serde(default = "yes")]
    pub enabled: bool,
    #[serde(default = "data_path")]
    pub root: PathBuf,
    #[serde(default = "zstd")]
    pub compression: String,
}
#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct StorageConfig {
    #[serde(default = "default_database")]
    pub database: DatabaseConfig,
    #[serde(default = "default_parquet")]
    pub parquet: ParquetConfig,
}
#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct AdjustmentConfig {
    #[serde(default = "raw")]
    pub default: String,
    #[serde(default = "adjustments")]
    pub supported: Vec<String>,
}
#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct ValidationConfig {
    #[serde(default = "yes")]
    pub enabled: bool,
    #[serde(default)]
    pub strict: bool,
}
#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct CleaningConfig {
    #[serde(default = "yes")]
    pub enabled: bool,
    #[serde(default = "yes")]
    pub quarantine_invalid_rows: bool,
}
#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct ProcessingConfig {
    #[serde(default = "default_adjustment")]
    pub adjustment: AdjustmentConfig,
    #[serde(default = "default_validation")]
    pub validation: ValidationConfig,
    #[serde(default = "default_cleaning")]
    pub cleaning: CleaningConfig,
}
#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct OutputConfig {
    #[serde(default)]
    pub enabled: bool,
    #[serde(default)]
    pub output_path: PathBuf,
}
#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct ExportsConfig {
    #[serde(default = "default_qlib")]
    pub qlib: OutputConfig,
    #[serde(default = "default_csv")]
    pub csv: OutputConfig,
    #[serde(default = "default_export_parquet")]
    pub parquet: OutputConfig,
}
#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct CollectionConfig {
    #[serde(default = "one")]
    pub default_strategy: u8,
    #[serde(default = "five")]
    pub update_overlap_days: u32,
    #[serde(default = "three")]
    pub max_retries: u32,
    #[serde(default = "delay")]
    pub request_delay_seconds: f64,
    #[serde(default = "two")]
    pub retry_base_seconds: u64,
    #[serde(default)]
    pub default_stock_limit: usize,
}
fn project_name() -> String {
    "Quant_Data".into()
}
fn timezone() -> String {
    "Asia/Shanghai".into()
}
fn start_date() -> String {
    "19900101".into()
}
fn end_date() -> String {
    "auto".into()
}
fn universe() -> String {
    "current_all".into()
}
fn duckdb() -> String {
    "duckdb".into()
}
fn db_path() -> PathBuf {
    "Database/ashare.duckdb".into()
}
fn data_path() -> PathBuf {
    "Data".into()
}
fn zstd() -> String {
    "zstd".into()
}
fn yes() -> bool {
    true
}
fn raw() -> String {
    "raw".into()
}
fn adjustments() -> Vec<String> {
    vec!["raw".into(), "qfq".into(), "hfq".into()]
}
fn one() -> u8 {
    1
}
fn five() -> u32 {
    5
}
fn three() -> u32 {
    3
}
fn delay() -> f64 {
    0.8
}
fn two() -> u64 {
    2
}

fn default_database() -> DatabaseConfig {
    DatabaseConfig {
        backend: duckdb(),
        path: db_path(),
    }
}
fn default_parquet() -> ParquetConfig {
    ParquetConfig {
        enabled: true,
        root: data_path(),
        compression: zstd(),
    }
}
fn default_adjustment() -> AdjustmentConfig {
    AdjustmentConfig {
        default: raw(),
        supported: adjustments(),
    }
}
fn default_validation() -> ValidationConfig {
    ValidationConfig {
        enabled: true,
        strict: false,
    }
}
fn default_cleaning() -> CleaningConfig {
    CleaningConfig {
        enabled: true,
        quarantine_invalid_rows: true,
    }
}
fn default_qlib() -> OutputConfig {
    OutputConfig {
        enabled: false,
        output_path: "Data/Qlib".into(),
    }
}
fn default_csv() -> OutputConfig {
    OutputConfig {
        enabled: false,
        output_path: "Exports/CSV".into(),
    }
}
fn default_export_parquet() -> OutputConfig {
    OutputConfig {
        enabled: true,
        output_path: "Exports/Parquet".into(),
    }
}

fn default_project() -> ProjectConfig {
    ProjectConfig {
        name: project_name(),
        timezone: timezone(),
    }
}
fn default_research() -> ResearchConfig {
    ResearchConfig {
        start_date: start_date(),
        end_date: end_date(),
        default_universe: universe(),
    }
}
fn source(provider: &str) -> ProviderConfig {
    ProviderConfig {
        provider: provider.into(),
        options: toml::Table::new(),
    }
}
fn default_sources() -> SourcesConfig {
    SourcesConfig {
        market: source("akshare"),
        universe: source("akshare"),
        calendar: source("akshare"),
        metadata: source("akshare"),
    }
}
fn default_storage() -> StorageConfig {
    StorageConfig {
        database: DatabaseConfig {
            backend: duckdb(),
            path: db_path(),
        },
        parquet: ParquetConfig {
            enabled: true,
            root: data_path(),
            compression: zstd(),
        },
    }
}
fn default_processing() -> ProcessingConfig {
    ProcessingConfig {
        adjustment: AdjustmentConfig {
            default: raw(),
            supported: adjustments(),
        },
        validation: ValidationConfig {
            enabled: true,
            strict: false,
        },
        cleaning: CleaningConfig {
            enabled: true,
            quarantine_invalid_rows: true,
        },
    }
}
fn default_exports() -> ExportsConfig {
    ExportsConfig {
        qlib: OutputConfig {
            enabled: false,
            output_path: "Data/Qlib".into(),
        },
        csv: OutputConfig {
            enabled: false,
            output_path: "Exports/CSV".into(),
        },
        parquet: OutputConfig {
            enabled: true,
            output_path: "Exports/Parquet".into(),
        },
    }
}
fn default_collection() -> CollectionConfig {
    CollectionConfig {
        default_strategy: one(),
        update_overlap_days: five(),
        max_retries: three(),
        request_delay_seconds: delay(),
        retry_base_seconds: two(),
        default_stock_limit: 0,
    }
}

impl AppConfig {
    pub fn load(path: Option<&Path>) -> Result<Self> {
        let root = env::var_os("QUANT_DATA_ROOT")
            .or_else(|| env::var_os("ASHARE_QUANT_ROOT"))
            .map(PathBuf::from)
            .unwrap_or(env::current_dir()?);
        let configured = path
            .map(PathBuf::from)
            .or_else(|| env::var_os("QUANT_DATA_CONFIG").map(PathBuf::from))
            .unwrap_or_else(|| PathBuf::from("config.toml"));
        let config_path = if configured.is_absolute() {
            configured
        } else {
            root.join(configured)
        };
        let mut value = toml::Value::try_from(default_config())?;
        if config_path.exists() {
            let user: toml::Value = toml::from_str(&fs::read_to_string(&config_path)?)?;
            merge(&mut value, user);
        }
        let mut cfg: AppConfig = value.try_into()?;
        cfg.project_root = root.canonicalize().unwrap_or_else(|_| root.clone());
        cfg.resolve_paths();
        cfg.validate()?;
        Ok(cfg)
    }
    fn resolve_paths(&mut self) {
        for p in [
            &mut self.storage.database.path,
            &mut self.storage.parquet.root,
            &mut self.exports.qlib.output_path,
            &mut self.exports.csv.output_path,
            &mut self.exports.parquet.output_path,
        ] {
            if p.is_relative() {
                *p = self.project_root.join(&*p);
            }
        }
    }
    pub fn validate(&self) -> Result<()> {
        let parse_date = |field: &str, value: &str| -> Result<NaiveDate> {
            NaiveDate::parse_from_str(value, "%Y%m%d").map_err(|_| {
                EngineError::Config(format!("{field} must be a real calendar date in YYYYMMDD"))
            })
        };

        let start = parse_date("research.start_date", &self.research.start_date)?;
        if self.research.end_date != "auto" {
            let end = parse_date("research.end_date", &self.research.end_date)?;
            if end < start {
                return Err(EngineError::Config(
                    "research.end_date must not precede research.start_date".into(),
                ));
            }
        }

        for (name, provider) in [
            ("market", &self.sources.market),
            ("universe", &self.sources.universe),
            ("calendar", &self.sources.calendar),
            ("metadata", &self.sources.metadata),
        ] {
            if provider.provider.trim().is_empty() {
                return Err(EngineError::Config(format!(
                    "sources.{name}.provider is empty"
                )));
            }
        }

        let adjustment = &self.processing.adjustment;
        let mut seen_adjustments = std::collections::BTreeSet::new();
        for value in &adjustment.supported {
            if !["raw", "qfq", "hfq"].contains(&value.as_str()) {
                return Err(EngineError::Config(format!(
                    "unsupported adjustment in processing.adjustment.supported: {value}"
                )));
            }
            if !seen_adjustments.insert(value.clone()) {
                return Err(EngineError::Config(format!(
                    "duplicate adjustment in processing.adjustment.supported: {value}"
                )));
            }
        }
        if !["raw", "qfq", "hfq"].contains(&adjustment.default.as_str()) {
            return Err(EngineError::Config("unsupported default adjustment".into()));
        }
        if !seen_adjustments.contains(&adjustment.default) {
            return Err(EngineError::Config(
                "default adjustment must be supported".into(),
            ));
        }

        if self.collection.request_delay_seconds < 0.0
            || !self.collection.request_delay_seconds.is_finite()
        {
            return Err(EngineError::Config(
                "request_delay_seconds must be finite and non-negative".into(),
            ));
        }

        Ok(())
    }
}
fn merge(base: &mut toml::Value, overlay: toml::Value) {
    if let (Some(a), Some(b)) = (base.as_table_mut(), overlay.as_table()) {
        for (k, v) in b {
            if let Some(old) = a.get_mut(k) {
                merge(old, v.clone())
            } else {
                a.insert(k.clone(), v.clone());
            }
        }
    } else {
        *base = overlay;
    }
}
fn default_config() -> AppConfig {
    AppConfig {
        project: default_project(),
        research: default_research(),
        sources: default_sources(),
        storage: default_storage(),
        processing: default_processing(),
        exports: default_exports(),
        collection: default_collection(),
        project_root: PathBuf::new(),
    }
}

#[cfg(test)]
mod hardening_tests {
    use super::*;

    #[test]
    fn rejects_impossible_calendar_date() {
        let mut config = default_config();
        config.research.start_date = "20260230".into();
        assert!(config.validate().is_err());
    }

    #[test]
    fn rejects_end_date_before_start_date() {
        let mut config = default_config();
        config.research.start_date = "20260102".into();
        config.research.end_date = "20260101".into();
        assert!(config.validate().is_err());
    }

    #[test]
    fn rejects_unsupported_adjustment_entry() {
        let mut config = default_config();
        config
            .processing
            .adjustment
            .supported
            .push("invalid".into());
        assert!(config.validate().is_err());
    }

    #[test]
    fn rejects_duplicate_adjustment_entry() {
        let mut config = default_config();
        config.processing.adjustment.supported.push("raw".into());
        assert!(config.validate().is_err());
    }
}
