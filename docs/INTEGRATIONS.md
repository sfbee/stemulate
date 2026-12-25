# Integration contracts

## Drum model adapter

The built-in detector classifies spectral-flux peaks into kick, snare or closed hi-hat. It is **not a learned model**; it cannot reliably distinguish simultaneous hits, toms/ride/crash, open/closed hats or articulations. For a trained model, write a small wrapper around your locally installed percussion transcription engine and configure a trusted JSON file, for example:

```json
{"argv": ["/path/to/venv/bin/python", "/path/to/your_drum_adapter.py", "{audio}"]}
```

No wrapper for a particular third-party trained drum model is bundled. The adapter receives an absolute PCM WAV path and must write ONLY a JSON array to stdout. Diagnostics go to stderr. An empty array means no events. Each event needs start and end seconds, class (see drum-map.example.json), and integer velocity 1–127; end must exceed start. The pipeline maps the class to MIDI pitches and clips events to stem duration. Adapter errors abort the project rather than invent notes. Only use adapter commands you trust: they execute locally with your permissions.

Custom maps override named classes in docs/drum-map.example.json. The defaults are General MIDI approximations, not a Roland-specific setup. Check your V-Drums module mapping and Ableton Drum Rack pad pitches, then adjust. The estimator uses only three of these classes; external adapters may use any supported class.

## Groovee

Use an existing folder that Groovee is configured to scan. StemScribe does not know your Groovee installation's schema or ingest command.

```bash
stemscribe-cli groovee-copy "/path/to/project" "/path/to/groovee/reference-midi"
```

This copies drum MIDI byte-for-byte to a unique project-based filename and refuses overwrite. Future work: read Groovee's actual manifest/API and create a versioned integration.

## Ableton MCP (optional)

Install/configure your Ableton MCP server and its Live remote script separately. The sample config uses the server command from your earlier Ableton client project:

```json
{"argv":["uvx","mcp-server-ableton-live@2.0.1"]}
```

After installing StemScribe's mcp extra, discover the actual tool schemas:

```bash
stemscribe-cli mcp docs/ableton-mcp.example.json
```

When the server advertises a relevant tool, explicitly call it with the documented argument object:

```bash
stemscribe-cli mcp docs/ableton-mcp.example.json \
  --tool '<advertised tool name>' --arguments '<valid JSON object>'
```

The generic bridge does not assume a MIDI-import command exists. If the server exposes one, provide the exported local file path exactly as required by its schema. Otherwise drag MIDI files into Live manually. The server may modify your Live set if you explicitly call a mutating tool. Only use locally trusted server configuration. The bridge is CLI-only and has not been connected to a real Live session in this workspace.
