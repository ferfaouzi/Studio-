import 'dart:ffi';
import 'dart:io';

import 'package:ffi/ffi.dart';

/// What the device really has, read from the OS (no guesses).
class HardwareInfo {
  const HardwareInfo({
    required this.totalRamMb,
    required this.availableRamMb,
    required this.cpuCores,
    this.freeStorageMb,
  });

  final int totalRamMb;
  final int availableRamMb;
  final int cpuCores;

  /// Null when the free space could not be measured.
  final int? freeStorageMb;

  /// Threads for llama.cpp. Phones such as the Galaxy A15 (Helio G99) have
  /// 2 fast + 6 efficiency cores: more than 4 threads heats the phone without
  /// making generation faster.
  int get inferenceThreads =>
      cpuCores <= 2 ? 1 : (cpuCores >= 8 ? 4 : cpuCores - 1);

  @override
  String toString() =>
      'RAM $availableRamMb/$totalRamMb Mo, $cpuCores cœurs, stockage libre ${freeStorageMb ?? '?'} Mo';
}

/// Parses /proc/meminfo (Linux and Android).
({int totalMb, int availableMb})? parseMeminfo(String text) {
  int? read(String key) {
    final m = RegExp('^$key:\\s+(\\d+) kB', multiLine: true).firstMatch(text);
    return m == null ? null : int.parse(m.group(1)!) ~/ 1024;
  }

  final total = read('MemTotal');
  final avail = read('MemAvailable') ?? read('MemFree');
  if (total == null || avail == null) return null;
  return (totalMb: total, availableMb: avail);
}

typedef HardwareProbe = Future<HardwareInfo> Function(String storageDir);

Future<HardwareInfo> probeHardware(String storageDir) async {
  var total = 0, avail = 0;
  try {
    final mem = parseMeminfo(await File('/proc/meminfo').readAsString());
    if (mem != null) {
      total = mem.totalMb;
      avail = mem.availableMb;
    }
  } catch (_) {}
  return HardwareInfo(
    totalRamMb: total,
    availableRamMb: avail,
    cpuCores: Platform.numberOfProcessors,
    freeStorageMb: freeSpaceMb(storageDir),
  );
}

// struct statvfs on 64-bit Linux (glibc) and Android (bionic) begins with
// f_bsize, f_frsize, f_blocks, f_bfree, f_bavail, all 8 bytes wide.
typedef _StatvfsC = Int32 Function(Pointer<Utf8>, Pointer<Uint8>);
typedef _StatvfsDart = int Function(Pointer<Utf8>, Pointer<Uint8>);

/// Free space for an unprivileged app at [dir], or null if unknown.
int? freeSpaceMb(String dir) {
  if (!(Platform.isLinux || Platform.isAndroid) || sizeOf<IntPtr>() != 8) {
    return null;
  }
  final buf = calloc<Uint8>(256);
  final path = dir.toNativeUtf8();
  try {
    final libc = DynamicLibrary.process();
    final statvfs = libc.lookupFunction<_StatvfsC, _StatvfsDart>('statvfs');
    if (statvfs(path, buf) != 0) return null;
    final words = buf.cast<Uint64>();
    final frsize = words[1] == 0 ? words[0] : words[1];
    return (words[4] * frsize) ~/ (1024 * 1024);
  } catch (_) {
    return null;
  } finally {
    calloc.free(buf);
    calloc.free(path);
  }
}
