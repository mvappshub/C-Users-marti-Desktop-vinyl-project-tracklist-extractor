# Final Cue Sheet Checker - Technical Documentation

## Project Overview

The **Final Cue Sheet Checker** is a Windows desktop application designed to extract and validate track information from vinyl record cue sheets in PDF format using AI-powered optical character recognition. The application processes PDF files containing vinyl record track listings, extracts track information using Large Language Models (LLMs), validates the data against expected schemas, and exports structured JSON data.

### Key Features

- **PDF Processing**: Converts PDF pages to high-resolution images for analysis
- **AI-Powered Extraction**: Uses OpenRouter API with vision-capable LLMs to extract track information
- **Data Validation**: Pydantic-based schema validation with automatic repair mechanisms
- **GUI Interface**: Modern desktop interface using CustomTkinter/Tkinter
- **Batch Processing**: Supports processing multiple PDF files simultaneously
- **Export Functionality**: Generates structured JSON exports for further processing

## Architecture Overview

### System Components

```mermaid
graph TB
    A[GUI Layer - gui.py] --> B[Core Logic - app.py]
    B --> C[Settings Management - settings_store.py]
    B --> D[PDF Processing - PyMuPDF]
    B --> E[LLM Integration - OpenRouter API]
    B --> F[Data Validation - Pydantic]
    G[Configuration - config.toml] --> C
    H[Environment - .env] --> E
    I[Export Directory] --> B
```

### File Structure

```
vinyl-project/
├── app.py                  # Core application logic and orchestration
├── gui.py                  # GUI implementation with CustomTkinter
├── settings_store.py       # Configuration management
├── config.toml            # Codex CLI configuration
├── .gitignore             # Git ignore patterns
├── AGENTS.md              # Development guidelines
├── README.md              # Project documentation
└── exports/               # Generated JSON exports
    ├── *_page1.json       # Extracted track data
    ├── *_text_page1.json  # Text-only exports
    └── ...
```

## Detailed Component Analysis

### 1. Core Application Logic (`app.py`)

#### Key Classes and Functions

**`AppCore` Class**
- Central orchestrator for all processing operations
- Manages PDF rendering, LLM communication, and data validation
- Implements retry and repair mechanisms for robust data extraction

**Main Methods:**
- `render_pdf()`: Converts PDF pages to PIL images using PyMuPDF
- `call_openrouter_vision()`: Communicates with OpenRouter API for text extraction
- `parse_and_validate()`: JSON parsing with Pydantic validation and repair
- `analyze_pdf()`: Main processing pipeline for PDF analysis
- `export_results()`: Handles JSON export functionality

**Data Models (Pydantic):**
```python
class Track(BaseModel):
    title: str
    side: str  # "A" or "B"
    position: int  # Track number (≥1)
    duration_seconds: int  # Duration in seconds (≥0)
    duration_formatted: str  # Format: "MM:SS"

class ExportModel(BaseModel):
    source_file: str
    path_id: str
    tracks: List[Track]
    side_durations: Dict[str, str]  # Side -> "MM:SS"
```

#### Error Handling and Validation

The application implements a multi-layer validation approach:

1. **JSON Parsing**: Initial strict parsing with fallback to heuristic repair
2. **Schema Validation**: Pydantic model validation with type coercion
3. **Data Repair**: Automatic correction of common formatting issues

**Repair Mechanisms:**
- Trailing comma removal
- Markdown fence removal
- String-to-integer conversion for numeric fields
- Format validation for duration strings

### 2. GUI Implementation (`gui.py`)

#### Interface Architecture

The GUI is built using a tabbed interface with the following components:

**Main Tabs:**
1. **Results Tab**: Primary interface showing analysis results
2. **Settings Tab**: Configuration management (includes file selection)
3. **Log Tab**: Real-time operation logging

**Key GUI Components:**

**Results Tab Features:**
- Project/Side overview with status indicators
- Filtering capabilities (All/OK/Mismatch)
- Detailed track information display
- Export functionality for selected results

**Settings Tab Features:**
- File selection and directory scanning
- LLM configuration (model, temperature, base URL)
- Image processing settings (DPI, format, quality)
- Prompt template editing
- Export directory configuration

**Threading and UI Updates:**
- Background processing for PDF analysis
- Queue-based UI updates to maintain responsiveness
- Real-time progress reporting through ribbon display

#### UI Thread Safety

```python
# Queue-based communication between worker threads and UI
self.ui_queue: "queue.Queue" = queue.Queue()
self.root.after(50, self._process_ui_queue)

# Example usage in worker threads
self.ui_queue.put(("log", message))
self.ui_queue.put(("results_update", filename, results))
```

### 3. Settings Management (`settings_store.py`)

#### Configuration Structure

The settings system uses a JSON-based configuration with deep merging capabilities:

```python
DEFAULT_SETTINGS = {
    "llm": {
        "base_url": "https://openrouter.ai/api/v1",
        "model": "openai/gpt-4o-mini",
        "temperature": 0.0,
    },
    "extract": {
        "dpi": 350,
        "max_side_px": 2000,
        "image_format": "jpeg",
        "jpeg_quality": 85,
    },
    "prompt_template": "...",  # LLM instruction template
    "export": {
        "default_dir": "exports",
    },
}
```

#### Settings Persistence

- **File Location**: `settings.json` (excluded from version control)
- **Backup Strategy**: Automatic backup creation on corruption detection
- **Merge Strategy**: Deep merging with defaults for forward compatibility

### 4. AI Integration

#### OpenRouter API Integration

The application uses the OpenAI SDK with OpenRouter's base URL to access various LLM models:

**API Configuration:**
- **Base URL**: `https://openrouter.ai/api/v1`
- **Authentication**: API key from environment variable `OPENROUTER_API_KEY`
- **Default Model**: `openai/gpt-4o-mini`
- **Temperature**: 0.0 (deterministic output)

**Vision Processing Pipeline:**
1. Convert PDF pages to high-resolution images (350 DPI default)
2. Resize images to maximum side length (2000px default)
3. Convert to data URLs (JPEG/PNG format)
4. Send to LLM with structured prompt
5. Parse and validate response

#### Prompt Engineering

The application uses a carefully crafted prompt template:

```
You are a careful extractor. Return STRICT JSON only, no prose, no markdown.
Schema: { "source_file": string, "path_id": string, "tracks": [
{ "title": string, "side": string, "position": integer, "duration_seconds": integer, "duration_formatted": "MM:SS" } ], 
"side_durations": { string: "MM:SS" } }.
- Validate times sum per side.
- Never include comments or trailing commas.
- If uncertain, best effort but always valid per schema.
```

### 5. Data Processing Pipeline

#### Complete Processing Flow

```mermaid
graph TD
    A[PDF Input] --> B[Render to Images]
    B --> C[Send to LLM]
    C --> D[Parse JSON Response]
    D --> E{Valid JSON?}
    E -->|No| F[Apply Repair Heuristics]
    F --> E
    E -->|Yes| G[Pydantic Validation]
    G --> H{Valid Schema?}
    H -->|No| I[Type Coercion]
    I --> G
    H -->|Yes| J[Export JSON]
    J --> K[Update GUI]
```

#### Performance Characteristics

**Target Performance Metrics:**
- P50: ≤ 30 seconds per page
- P95: ≤ 45 seconds per page

**Optimization Strategies:**
- Configurable image resolution and compression
- Efficient memory management for large PDFs
- Background processing with progress reporting

## Dependencies and Requirements

### Core Dependencies

**Required Python Packages:**
```python
# PDF Processing
PyMuPDF (fitz)  # PDF rendering and image extraction

# Image Processing
Pillow (PIL)    # Image manipulation and format conversion

# AI Integration
openai          # OpenAI SDK for API communication

# Data Validation
pydantic        # Schema validation and data modeling

# GUI Framework
customtkinter   # Modern UI components (preferred)
tkinter         # Fallback GUI framework (built-in)

# Configuration
python-dotenv   # Environment variable loading (optional)
```

**Optional Dependencies:**
- `python-dotenv`: For `.env` file loading (graceful fallback if missing)

### Environment Setup

**Required Environment Variables:**
```bash
OPENROUTER_API_KEY=your_api_key_here
```

**Optional Environment Variables:**
```bash
FCS_INPUT_DIR=./input_pdfs  # Default input directory for CLI mode
```

## Configuration Management

### Settings Hierarchy

1. **Default Settings**: Hardcoded in `settings_store.py`
2. **Persistent Settings**: Loaded from `settings.json`
3. **Runtime Settings**: Modified through GUI interface
4. **Environment Variables**: API keys and optional overrides

### Configuration Files

#### `settings.json` (Runtime Configuration)
```json
{
  "llm": {
    "base_url": "https://openrouter.ai/api/v1",
    "model": "openai/gpt-4o-mini",
    "temperature": 0.0
  },
  "extract": {
    "dpi": 350,
    "max_side_px": 2000,
    "image_format": "jpeg",
    "jpeg_quality": 85
  },
  "export": {
    "default_dir": "exports"
  },
  "prompt_template": "..."
}
```

#### `config.toml` (Development Configuration)
- Codex CLI configuration
- Development environment settings
- Not used by the main application

#### `.env` (Environment Variables)
```bash
OPENROUTER_API_KEY=your_openrouter_api_key
```

## Data Models and Schemas

### Input Data Expectations

The application expects PDF files containing vinyl record cue sheets with:
- Track listings with titles, sides (A/B), and durations
- Side-by-side or structured layout
- Clear text that can be OCR'd by vision models

### Output Data Format

#### Main Export Schema (`ExportModel`)
```json
{
  "source_file": "string",      // Original PDF filename or identifier
  "path_id": "string",          // Unique identifier for the processing run
  "tracks": [                   // Array of track objects
    {
      "title": "string",        // Track title
      "side": "string",         // Vinyl side ("A", "B", etc.)
      "position": 1,            // Track position on side (1-based)
      "duration_seconds": 180,  // Duration in seconds
      "duration_formatted": "03:00"  // Duration in MM:SS format
    }
  ],
  "side_durations": {           // Total duration per side
    "A": "24:30",
    "B": "22:15"
  }
}
```

#### Processing Results
Each page processing generates a `PageResult` object:
```python
@dataclass
class PageResult:
    page_index: int                    # 0-based page index
    success: bool                      # Processing success flag
    duration_s: float                  # Processing time in seconds
    error: Optional[str] = None        # Error message if failed
    export: Optional[Dict[str, Any]] = None  # Extracted data if successful
```

## Error Handling and Robustness

### Error Categories

1. **Environment Errors**
   - Missing dependencies (graceful degradation)
   - Missing API keys (clear error messages)
   - Invalid configuration files (automatic repair)

2. **Processing Errors**
   - PDF rendering failures (per-page error tracking)
   - API communication errors (retry mechanisms)
   - JSON parsing errors (repair heuristics)

3. **Validation Errors**
   - Schema validation failures (type coercion)
   - Data inconsistencies (best-effort correction)

### Recovery Mechanisms

**JSON Repair Pipeline:**
1. Initial strict parsing attempt
2. Markdown fence removal
3. Trailing comma elimination
4. Bracket extraction for partial JSON
5. Type coercion for validation errors

**Graceful Degradation:**
- Optional dependency handling with try/catch imports
- Fallback UI frameworks (CustomTkinter → Tkinter)
- Backup configuration file creation

## Security Considerations

### API Key Management
- API keys stored only in environment variables
- No API keys in source code or configuration files
- `.env` files excluded from version control

### Data Privacy
- No data transmitted except to configured LLM endpoints
- Local processing for PDF rendering and validation
- Temporary image data cleaned up after processing

### Input Validation
- File path validation and sanitization
- Configuration value bounds checking
- Safe JSON parsing with size limits

## Performance Optimization

### Image Processing Optimization
- Configurable DPI settings (trade-off: quality vs. speed)
- Maximum image size limits to prevent memory issues
- Efficient image format selection (JPEG vs. PNG)

### Memory Management
- Streaming PDF processing (page-by-page)
- Image cleanup after processing
- Bounded queue sizes for UI updates

### Concurrent Processing
- Background threading for PDF analysis
- Non-blocking UI updates
- Efficient queue-based communication

## Testing and Quality Assurance

### Testing Strategy
- Unit tests for core data processing functions
- Integration tests for API communication
- GUI testing for user interface components
- Error injection testing for robustness

### Code Quality
- Type hints throughout codebase
- Pydantic schema validation
- Comprehensive error handling
- Documentation and comments

## Deployment and Distribution

### Development Setup
```bash
# Clone repository
git clone <repository_url>
cd vinyl-project

# Install dependencies
pip install PyMuPDF Pillow openai pydantic customtkinter python-dotenv

# Configure environment
echo "OPENROUTER_API_KEY=your_key_here" > .env

# Run application
python gui.py  # GUI mode
python app.py  # CLI mode
```

### Production Deployment
- Executable packaging with PyInstaller or similar
- Dependency bundling for standalone distribution
- Configuration file templates
- User documentation and setup guides

## Maintenance and Updates

### Monitoring
- Performance metrics tracking (processing times)
- Error rate monitoring
- API usage tracking

### Update Strategy
- Backward-compatible configuration changes
- Graceful migration for settings format changes
- API endpoint and model updates

### Documentation Updates
- Keep technical documentation in sync with code changes
- Update user guides for new features
- Maintain example configurations

## Troubleshooting Guide

### Common Issues

1. **Missing API Key**
   - Error: "Missing OPENROUTER_API_KEY in environment/.env"
   - Solution: Set environment variable or create `.env` file

2. **PDF Processing Failures**
   - Error: "PyMuPDF (fitz) is not installed"
   - Solution: Install PyMuPDF with `pip install PyMuPDF`

3. **GUI Framework Issues**
   - Fallback from CustomTkinter to standard Tkinter
   - Install CustomTkinter for modern UI: `pip install customtkinter`

4. **JSON Parsing Errors**
   - Automatic repair mechanisms handle most cases
   - Check LLM model compatibility and prompt template

5. **Performance Issues**
   - Reduce DPI settings in configuration
   - Lower maximum image size
   - Use JPEG format with appropriate quality settings

### Debugging Tools
- Comprehensive logging system with timestamps
- Detailed error messages with context
- Performance timing for optimization
- Configuration validation and reporting

## Future Enhancements

### Planned Features
- Support for additional document formats
- Enhanced OCR post-processing
- Batch export capabilities
- Advanced filtering and search
- Configuration profiles for different use cases

### Scalability Improvements
- Multi-threaded processing for large batches
- Cloud-based processing options
- API integration for external systems
- Database storage for large datasets

---

This technical documentation provides a comprehensive overview of the Final Cue Sheet Checker application, covering all aspects from architecture to deployment. The modular design ensures maintainability while the robust error handling provides reliability for production use.