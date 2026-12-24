use crate::{
    config::{AppConfig, ProviderConfig},
    error::{EngineError, Result},
    providers::registry::{ProviderCategory, ProviderInstance, ProviderRegistry},
};

fn source_config(config: &AppConfig, category: ProviderCategory) -> &ProviderConfig {
    match category {
        ProviderCategory::Market => &config.sources.market,
        ProviderCategory::Universe => &config.sources.universe,
        ProviderCategory::Calendar => &config.sources.calendar,
        ProviderCategory::Metadata => &config.sources.metadata,
    }
}

pub fn create_provider(
    config: &AppConfig,
    category: ProviderCategory,
    registry: &ProviderRegistry,
) -> Result<ProviderInstance> {
    let source = source_config(config, category);
    if source.provider.trim().is_empty() {
        return Err(EngineError::ProviderConstruction(format!(
            "sources.{}.provider is empty",
            category.as_str()
        )));
    }

    registry.create_with_config(category, &source.provider, source)
}

pub fn create_all_providers(
    config: &AppConfig,
    registry: &ProviderRegistry,
) -> Result<Vec<(ProviderCategory, ProviderInstance)>> {
    let mut providers = Vec::with_capacity(4);
    for category in [
        ProviderCategory::Market,
        ProviderCategory::Universe,
        ProviderCategory::Calendar,
        ProviderCategory::Metadata,
    ] {
        let instance = create_provider(config, category, registry)?;
        providers.push((category, instance));
    }
    Ok(providers)
}
