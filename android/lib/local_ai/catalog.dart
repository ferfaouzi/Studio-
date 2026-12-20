import 'hardware.dart';

/// A GGUF model the app can download and run with llama.cpp.
///
/// Size and SHA-256 are not hard-coded: they are read from the Hugging Face
/// API (`lfs.oid` / `lfs.size`) before the download starts, and the file is
/// checked against them before it is ever loaded.
class ModelEntry {
  const ModelEntry({
    required this.id,
    required this.name,
    required this.repo,
    required this.file,
    required this.approxSizeMb,
    required this.minTotalRamMb,
    required this.contextSize,
    required this.note,
  });

  final String id;
  final String name;
  final String repo;
  final String file;
  final int approxSizeMb;
  final int minTotalRamMb;
  final int contextSize;
  final String note;

  /// RAM needed to load: weights + KV cache + runtime, measured as roughly
  /// 1.25 × the file for Q4 models at these context sizes.
  int get loadRamMb => (approxSizeMb * 1.25).round() + 150;

  Uri downloadUrl(String hubBase) =>
      Uri.parse('$hubBase/$repo/resolve/main/$file');
  Uri metadataUrl(String hubBase) =>
      Uri.parse('$hubBase/api/models/$repo/tree/main');
}

/// Qwen2.5-Coder Instruct (Apache-2.0), official GGUF builds by Qwen, Q4_K_M.
const modelCatalog = <ModelEntry>[
  ModelEntry(
    id: 'qwen2.5-coder-0.5b-q4km',
    name: 'Qwen2.5-Coder 0.5B (Q4_K_M)',
    repo: 'Qwen/Qwen2.5-Coder-0.5B-Instruct-GGUF',
    file: 'qwen2.5-coder-0.5b-instruct-q4_k_m.gguf',
    approxSizeMb: 400,
    minTotalRamMb: 2500,
    contextSize: 4096,
    note: 'Très rapide, qualité limitée. Pour téléphones 3–4 Go.',
  ),
  ModelEntry(
    id: 'qwen2.5-coder-1.5b-q4km',
    name: 'Qwen2.5-Coder 1.5B (Q4_K_M)',
    repo: 'Qwen/Qwen2.5-Coder-1.5B-Instruct-GGUF',
    file: 'qwen2.5-coder-1.5b-instruct-q4_k_m.gguf',
    approxSizeMb: 1100,
    minTotalRamMb: 4000,
    contextSize: 4096,
    note: 'Bon compromis vitesse/qualité, chauffe peu.',
  ),
  ModelEntry(
    id: 'qwen2.5-coder-3b-q4km',
    name: 'Qwen2.5-Coder 3B (Q4_K_M)',
    repo: 'Qwen/Qwen2.5-Coder-3B-Instruct-GGUF',
    file: 'qwen2.5-coder-3b-instruct-q4_k_m.gguf',
    approxSizeMb: 2100,
    minTotalRamMb: 7000,
    contextSize: 4096,
    note: 'Meilleure qualité possible sur un téléphone 8 Go (Galaxy A15).',
  ),
  ModelEntry(
    id: 'qwen2.5-coder-7b-q4km',
    name: 'Qwen2.5-Coder 7B (Q4_K_M)',
    repo: 'Qwen/Qwen2.5-Coder-7B-Instruct-GGUF',
    file: 'qwen2.5-coder-7b-instruct-q4_k_m.gguf',
    approxSizeMb: 4700,
    minTotalRamMb: 12000,
    contextSize: 8192,
    note: 'Pour PC (Windows) ou téléphone 12 Go et plus.',
  ),
];

ModelEntry? modelById(String id) {
  for (final m in modelCatalog) {
    if (m.id == id) return m;
  }
  return null;
}

/// Why a model does or does not fit this device.
enum Fit { ok, notEnoughRam, notEnoughStorage }

Fit fitFor(ModelEntry m, HardwareInfo hw) {
  if (hw.totalRamMb > 0 && hw.totalRamMb < m.minTotalRamMb) {
    return Fit.notEnoughRam;
  }
  final free = hw.freeStorageMb;
  if (free != null && free < m.approxSizeMb + 300) return Fit.notEnoughStorage;
  return Fit.ok;
}

/// The largest model that fits, or null when none does.
ModelEntry? recommendedModel(
  HardwareInfo hw, [
  List<ModelEntry> catalog = modelCatalog,
]) {
  ModelEntry? best;
  for (final m in catalog) {
    if (fitFor(m, hw) == Fit.ok &&
        (best == null || m.approxSizeMb > best.approxSizeMb)) {
      best = m;
    }
  }
  return best;
}
