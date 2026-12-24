use thiserror::Error;
pub type Result<T> = std::result::Result<T, EngineError>;
#[derive(Debug, Error)]
pub enum EngineError {
    #[error("configuration error: {0}")]
    Config(String),
    #[error("provider contract error: {0}")]
    ProviderContract(String),
    #[error("provider not found: {category}:{name}")]
    ProviderNotFound { category: String, name: String },
    #[error("provider construction failed: {0}")]
    ProviderConstruction(String),
    #[error(transparent)]
    Io(#[from] std::io::Error),
    #[error(transparent)]
    Toml(#[from] toml::de::Error),
    #[error(transparent)]
    TomlSer(#[from] toml::ser::Error),
    #[error(transparent)]
    Chrono(#[from] chrono::ParseError),
}
