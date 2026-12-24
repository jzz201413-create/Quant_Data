use crate::{
    config::ProviderConfig,
    error::{EngineError, Result},
    providers::base::*,
};
use std::{collections::BTreeMap, sync::Arc};

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum ProviderCategory {
    Market,
    Universe,
    Calendar,
    Metadata,
}

impl ProviderCategory {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Market => "market",
            Self::Universe => "universe",
            Self::Calendar => "calendar",
            Self::Metadata => "metadata",
        }
    }
}

pub enum ProviderInstance {
    Market(Arc<dyn MarketDataProvider>),
    Universe(Arc<dyn UniverseProvider>),
    Calendar(Arc<dyn CalendarProvider>),
    Metadata(Arc<dyn MetadataProvider>),
}

impl ProviderInstance {
    pub fn category(&self) -> ProviderCategory {
        match self {
            Self::Market(_) => ProviderCategory::Market,
            Self::Universe(_) => ProviderCategory::Universe,
            Self::Calendar(_) => ProviderCategory::Calendar,
            Self::Metadata(_) => ProviderCategory::Metadata,
        }
    }

    pub fn provider_name(&self) -> &'static str {
        match self {
            Self::Market(provider) => provider.provider_name(),
            Self::Universe(provider) => provider.provider_name(),
            Self::Calendar(provider) => provider.provider_name(),
            Self::Metadata(provider) => provider.provider_name(),
        }
    }
}

type Constructor = Arc<dyn Fn(&ProviderConfig) -> Result<ProviderInstance> + Send + Sync>;

#[derive(Default)]
pub struct ProviderRegistry {
    entries: BTreeMap<(ProviderCategory, String), Constructor>,
}

impl ProviderRegistry {
    pub fn new() -> Self {
        Self::default()
    }

    /// Register a provider whose constructor does not need provider-specific options.
    ///
    /// This compatibility API delegates to `register_configured` and intentionally
    /// ignores the supplied configuration.
    pub fn register<F>(
        &mut self,
        category: ProviderCategory,
        name: &str,
        replace: bool,
        constructor: F,
    ) -> Result<()>
    where
        F: Fn() -> Result<ProviderInstance> + Send + Sync + 'static,
    {
        self.register_configured(category, name, replace, move |_| constructor())
    }

    /// Register a provider constructor that receives its own source configuration.
    pub fn register_configured<F>(
        &mut self,
        category: ProviderCategory,
        name: &str,
        replace: bool,
        constructor: F,
    ) -> Result<()>
    where
        F: Fn(&ProviderConfig) -> Result<ProviderInstance> + Send + Sync + 'static,
    {
        let name = normalize(name)?;
        let key = (category, name);
        if self.entries.contains_key(&key) && !replace {
            let (_, name) = &key;
            return Err(EngineError::ProviderContract(format!(
                "Provider {}:{name} is already registered",
                category.as_str()
            )));
        }
        self.entries.insert(key, Arc::new(constructor));
        Ok(())
    }

    /// Create with an empty/default source configuration.
    ///
    /// Kept for callers that register providers through the legacy zero-argument API.
    pub fn create(&self, category: ProviderCategory, name: &str) -> Result<ProviderInstance> {
        let normalized = normalize(name)?;
        let config = ProviderConfig {
            provider: normalized.clone(),
            options: toml::Table::new(),
        };
        self.create_with_config(category, &normalized, &config)
    }

    /// Create a provider and validate category and implementation identity.
    pub fn create_with_config(
        &self,
        category: ProviderCategory,
        name: &str,
        config: &ProviderConfig,
    ) -> Result<ProviderInstance> {
        let name = normalize(name)?;
        let ctor = self.entries.get(&(category, name.clone())).ok_or_else(|| {
            EngineError::ProviderNotFound {
                category: category.as_str().into(),
                name: name.clone(),
            }
        })?;

        let instance = ctor(config)?;
        if instance.category() != category {
            return Err(EngineError::ProviderContract(format!(
                "Factory for {}:{name} returned an incompatible provider category",
                category.as_str()
            )));
        }

        let actual_name = normalize(instance.provider_name())?;
        if actual_name != name {
            return Err(EngineError::ProviderContract(format!(
                "Registered provider {}:{name} returned implementation identity {actual_name}",
                category.as_str()
            )));
        }

        Ok(instance)
    }

    pub fn list(&self, category: Option<ProviderCategory>) -> BTreeMap<String, Vec<String>> {
        let mut result = BTreeMap::new();
        for (cat, name) in self.entries.keys() {
            if category.is_none_or(|c| c == *cat) {
                result
                    .entry(cat.as_str().to_string())
                    .or_insert_with(Vec::new)
                    .push(name.clone());
            }
        }
        result
    }
}

fn normalize(value: &str) -> Result<String> {
    let normalized = value.trim().to_ascii_lowercase();
    if normalized.is_empty() {
        Err(EngineError::ProviderContract(
            "Provider category/name cannot be empty".into(),
        ))
    } else {
        Ok(normalized)
    }
}

#[cfg(test)]
mod hardening_tests {
    use super::*;
    use crate::models::MarketDailyBar;
    use chrono::NaiveDate;
    use std::sync::atomic::{AtomicBool, Ordering};

    struct MockMarket {
        name: &'static str,
    }

    impl MarketDataProvider for MockMarket {
        fn provider_name(&self) -> &'static str {
            self.name
        }

        fn fetch_daily(
            &self,
            _symbol: &str,
            _start_date: NaiveDate,
            _end_date: NaiveDate,
            _adjustment: &str,
        ) -> Result<Vec<MarketDailyBar>> {
            Ok(Vec::new())
        }
    }

    #[test]
    fn configured_constructor_receives_provider_options() {
        let mut registry = ProviderRegistry::new();
        let observed = Arc::new(AtomicBool::new(false));
        let observed_in_constructor = Arc::clone(&observed);

        registry
            .register_configured(ProviderCategory::Market, "akshare", false, move |config| {
                observed_in_constructor
                    .store(config.options.contains_key("timeout"), Ordering::SeqCst);
                Ok(ProviderInstance::Market(Arc::new(MockMarket {
                    name: "akshare",
                })))
            })
            .unwrap();

        let mut options = toml::Table::new();
        options.insert("timeout".into(), toml::Value::Integer(30));
        let config = ProviderConfig {
            provider: "akshare".into(),
            options,
        };

        registry
            .create_with_config(ProviderCategory::Market, "akshare", &config)
            .unwrap();
        assert!(observed.load(Ordering::SeqCst));
    }

    #[test]
    fn rejects_provider_identity_mismatch() {
        let mut registry = ProviderRegistry::new();
        registry
            .register(ProviderCategory::Market, "akshare", false, || {
                Ok(ProviderInstance::Market(Arc::new(MockMarket {
                    name: "different-provider",
                })))
            })
            .unwrap();

        let result = registry.create(ProviderCategory::Market, "akshare");
        assert!(matches!(result, Err(EngineError::ProviderContract(_))));
    }
}
