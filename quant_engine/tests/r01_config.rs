use quant_engine::config::AppConfig;

#[test]
fn default_config_loads_and_contains_expected_platform_defaults() {
    let dir = tempfile::tempdir().expect("temporary directory");
    let missing = dir.path().join("missing-config.toml");
    let config = AppConfig::load(Some(&missing)).expect("default config should load");

    assert_eq!(config.project.name, "Quant_Data");
    assert_eq!(config.project.timezone, "Asia/Shanghai");
    assert_eq!(config.research.start_date, "19900101");
    assert_eq!(config.research.end_date, "auto");
    assert_eq!(config.processing.adjustment.default, "raw");
    assert_eq!(
        config.processing.adjustment.supported,
        vec!["raw", "qfq", "hfq"]
    );
    assert_eq!(config.sources.market.provider, "akshare");
    assert!(config.storage.database.path.is_absolute());
}

#[test]
fn config_file_overrides_defaults_and_preserves_unset_defaults() {
    let dir = tempfile::tempdir().expect("temporary directory");
    let config_path = dir.path().join("config.toml");
    std::fs::write(
        &config_path,
        r#"
[project]
name = "Quant_Engine_Test"

[research]
start_date = "20200102"

[sources.market]
provider = "fixture"
timeout = 12
"#,
    )
    .expect("write config");

    let config = AppConfig::load(Some(&config_path)).expect("config should load");

    assert_eq!(config.project.name, "Quant_Engine_Test");
    assert_eq!(config.research.start_date, "20200102");
    assert_eq!(config.research.end_date, "auto");
    assert_eq!(config.sources.market.provider, "fixture");
    assert_eq!(
        config
            .sources
            .market
            .options
            .get("timeout")
            .and_then(toml::Value::as_integer),
        Some(12)
    );
    assert_eq!(config.sources.calendar.provider, "akshare");
}

#[test]
fn invalid_research_date_is_rejected() {
    let dir = tempfile::tempdir().expect("temporary directory");
    let config_path = dir.path().join("invalid.toml");
    std::fs::write(
        &config_path,
        r#"
[research]
start_date = "2020-01-02"
"#,
    )
    .expect("write config");

    let error = AppConfig::load(Some(&config_path)).expect_err("invalid date must fail");
    assert!(error.to_string().contains("research.start_date"));
}
