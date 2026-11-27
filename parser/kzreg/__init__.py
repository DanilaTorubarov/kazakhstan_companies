import warnings

# macOS system Python links LibreSSL; urllib3 v2 warns on import. Harmless here.
warnings.filterwarnings("ignore", message=".*OpenSSL.*")

__version__ = "1.0.0"
