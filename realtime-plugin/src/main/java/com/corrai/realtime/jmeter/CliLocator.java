package com.corrai.realtime.jmeter;

import java.io.File;
import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.prefs.Preferences;

/**
 * Discovers the Python CorrAI CLI executable ({@code correlateiq} or venv Python fallback)
 * and persists the user's preferred override path.
 */
public final class CliLocator {

    private static final String PREF_KEY_EXE = "correlateiq.exe";
    private static final Preferences PREFS = Preferences.userNodeForPackage(CliLocator.class);

    private CliLocator() {}

    /**
     * Resolved subprocess command for {@code correlateiq live-worker}.
     */
    public static final class ResolvedCommand {
        public final File executable;
        public final File workingDirectory;
        public final List<String> command;

        public ResolvedCommand(File executable, File workingDirectory, List<String> command) {
            this.executable = executable;
            this.workingDirectory = workingDirectory;
            this.command = command;
        }
    }

    public static ResolvedCommand buildLiveWorkerCommand(File override, File configFile) {
        File exe = findExecutable(override);
        if (exe == null || !exe.isFile()) {
            throw new IllegalStateException(
                    "Could not find correlateiq CLI executable. Select correlateiq.exe "
                            + "(for example D:\\CorrAI2\\.venv\\Scripts\\correlateiq.exe) "
                            + "in the CorrAI Real-Time dialog.");
        }
        File workDir = findWorkingDirectory(exe);
        List<String> cmd = new ArrayList<>();
        cmd.add(exe.getAbsolutePath());
        String nameLower = exe.getName().toLowerCase(Locale.ROOT);
        if (nameLower.startsWith("python")) {
            cmd.add("-m");
            cmd.add("correlateiq.cli");
        }
        cmd.add("live-worker");
        if (configFile != null && configFile.isFile()) {
            cmd.add("--config");
            cmd.add(configFile.getAbsolutePath());
        }
        return new ResolvedCommand(exe, workDir, cmd);
    }

    public static File findExecutable(File override) {
        if (override != null) {
            File resolved = resolveExecutableFromInput(override);
            if (resolved != null) {
                return resolved;
            }
        }

        List<File> candidates = new ArrayList<>();
        String sysProp = System.getProperty(PREF_KEY_EXE);
        if (sysProp != null && !sysProp.trim().isEmpty()) {
            File resolved = resolveExecutableFromInput(new File(sysProp.trim()));
            if (resolved != null) {
                candidates.add(resolved);
            }
        }

        String saved = PREFS.get(PREF_KEY_EXE, "");
        if (saved != null && !saved.trim().isEmpty()) {
            File resolved = resolveExecutableFromInput(new File(saved.trim()));
            if (resolved != null) {
                candidates.add(resolved);
            }
        }

        // Also honor preference saved by the offline correlateiq plugin if present
        try {
            Preferences offlinePrefs = Preferences.userRoot().node("com/correlateiq/jmeter");
            String offlineSaved = offlinePrefs.get(PREF_KEY_EXE, "");
            if (offlineSaved != null && !offlineSaved.trim().isEmpty()) {
                File resolved = resolveExecutableFromInput(new File(offlineSaved.trim()));
                if (resolved != null) {
                    candidates.add(resolved);
                }
            }
        } catch (Exception ignored) {
            // Optional cross-plugin lookup
        }

        String envBin = System.getenv("CORRELATEIQ_BIN");
        if (envBin != null && !envBin.trim().isEmpty()) {
            File resolved = resolveExecutableFromInput(new File(envBin.trim()));
            if (resolved != null) {
                candidates.add(resolved);
            }
        }

        for (File repoRoot : discoverCandidateRepoDirs()) {
            addRepoCandidates(candidates, repoRoot);
        }

        File onPath = findOnPath(isWindows() ? "correlateiq.exe" : "correlateiq");
        if (onPath != null) {
            candidates.add(onPath);
        }

        for (File candidate : candidates) {
            if (candidate != null && candidate.isFile()) {
                return candidate;
            }
        }
        return null;
    }

    public static File resolveExecutableFromInput(File input) {
        if (input == null) {
            return null;
        }
        if (input.isFile()) {
            return input;
        }
        if (input.isDirectory()) {
            List<File> probes = new ArrayList<>();
            addRepoCandidates(probes, input);
            probes.add(new File(input, "correlateiq.exe"));
            probes.add(new File(input, "correlateiq"));
            for (File probe : probes) {
                if (probe.isFile()) {
                    return probe;
                }
            }
        }
        return null;
    }

    public static void savePreferredExecutable(File executable) {
        File resolved = resolveExecutableFromInput(executable);
        if (resolved != null && resolved.isFile()) {
            PREFS.put(PREF_KEY_EXE, resolved.getAbsolutePath());
        }
    }

    private static File findWorkingDirectory(File executable) {
        File cur = executable.getParentFile();
        for (int i = 0; i < 4 && cur != null; i++) {
            if (new File(cur, "correlateiq" + File.separator + "cli.py").isFile()
                    || new File(cur, "pyproject.toml").isFile()) {
                return cur;
            }
            cur = cur.getParentFile();
        }
        return executable.getParentFile() != null ? executable.getParentFile() : new File(".");
    }

    private static Set<File> discoverCandidateRepoDirs() {
        Set<File> dirs = new LinkedHashSet<>();
        String userDir = System.getProperty("user.dir", ".");
        File cwd = new File(userDir);
        dirs.add(cwd);
        if (cwd.getParentFile() != null) {
            dirs.add(cwd.getParentFile());
        }

        String userHome = System.getProperty("user.home", "");
        if (!userHome.isEmpty()) {
            dirs.add(new File(userHome, "CorrAI2"));
            dirs.add(new File(userHome, "CorrAI"));
            for (String sub : new String[] {
                "Downloads",
                "Desktop",
                "Documents",
                "OneDrive" + File.separator + "Desktop",
                "OneDrive" + File.separator + "Documents"
            }) {
                File folder = new File(userHome, sub);
                dirs.add(new File(folder, "CorrAI2"));
                dirs.add(new File(folder, "CorrAI"));
            }
        }

        dirs.add(new File("C:\\CorrAI2"));
        dirs.add(new File("D:\\CorrAI2"));
        dirs.add(new File("C:\\CorrAI"));
        dirs.add(new File("D:\\CorrAI"));
        return dirs;
    }

    private static void addRepoCandidates(List<File> out, File root) {
        if (root == null) {
            return;
        }
        out.add(new File(root, ".venv\\Scripts\\correlateiq.exe"));
        out.add(new File(root, "venv\\Scripts\\correlateiq.exe"));
        out.add(new File(root, ".venv/bin/correlateiq"));
        out.add(new File(root, "venv/bin/correlateiq"));
        if (new File(root, "correlateiq" + File.separator + "cli.py").isFile()) {
            out.add(new File(root, ".venv\\Scripts\\python.exe"));
            out.add(new File(root, "venv\\Scripts\\python.exe"));
            out.add(new File(root, ".venv/bin/python"));
            out.add(new File(root, "venv/bin/python"));
        }
    }

    private static File findOnPath(String binaryName) {
        String path = System.getenv("PATH");
        if (path == null || path.isEmpty()) {
            return null;
        }
        for (String entry : path.split(java.util.regex.Pattern.quote(File.pathSeparator))) {
            if (entry == null || entry.trim().isEmpty()) {
                continue;
            }
            File candidate = new File(entry.trim(), binaryName);
            if (candidate.isFile()) {
                return candidate;
            }
        }
        return null;
    }

    private static boolean isWindows() {
        return System.getProperty("os.name", "").toLowerCase(Locale.ROOT).contains("win");
    }
}
