package com.correlateiq.jmeter;

import java.io.BufferedReader;
import java.io.File;
import java.io.IOException;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.function.Consumer;
import java.util.prefs.Preferences;

/**
 * Executes the CorrelateIQ CLI engine from JMeter and locates generated artifacts.
 */
public final class CorrelateIQRunner {

    private static final String PREF_EXE_KEY = "correlateiq_exe_path";
    private static final Preferences PREFS =
            Preferences.userNodeForPackage(CorrelateIQRunner.class);

    public static final class RequestSpec {
        public final File executable;
        public final File run1Xml;
        public final File run2Xml;
        public final File recordedJmx;
        public final File inputsCsv;
        public final File outputDir;
        public final String paramMode; // "csv" or "udv"
        public final String csvFilename;
        public final String threadGroupName;
        public final boolean detectSameValueTokens;
        public final String includeHostsCsv;
        public final String excludeHostsCsv;
        public final String excludeMethodsCsv;

        public RequestSpec(
                File executable,
                File run1Xml,
                File run2Xml,
                File recordedJmx,
                File inputsCsv,
                File outputDir,
                String paramMode) {
            this(executable, run1Xml, run2Xml, recordedJmx, inputsCsv, outputDir,
                    paramMode, "data/users.csv", "SCR01", true, "", "", "");
        }

        public RequestSpec(
                File executable,
                File run1Xml,
                File run2Xml,
                File recordedJmx,
                File inputsCsv,
                File outputDir,
                String paramMode,
                String csvFilename,
                String threadGroupName) {
            this(executable, run1Xml, run2Xml, recordedJmx, inputsCsv, outputDir,
                    paramMode, csvFilename, threadGroupName, true, "", "", "");
        }

        public RequestSpec(
                File executable,
                File run1Xml,
                File run2Xml,
                File recordedJmx,
                File inputsCsv,
                File outputDir,
                String paramMode,
                String csvFilename,
                String threadGroupName,
                boolean detectSameValueTokens) {
            this(executable, run1Xml, run2Xml, recordedJmx, inputsCsv, outputDir,
                    paramMode, csvFilename, threadGroupName, detectSameValueTokens, "", "", "");
        }

        public RequestSpec(
                File executable,
                File run1Xml,
                File run2Xml,
                File recordedJmx,
                File inputsCsv,
                File outputDir,
                String paramMode,
                String csvFilename,
                String threadGroupName,
                boolean detectSameValueTokens,
                String includeHostsCsv,
                String excludeHostsCsv,
                String excludeMethodsCsv) {
            this.executable = executable;
            this.run1Xml = run1Xml;
            this.run2Xml = run2Xml;
            this.recordedJmx = recordedJmx;
            this.inputsCsv = inputsCsv;
            this.outputDir = outputDir;
            this.paramMode = (paramMode != null && !paramMode.trim().isEmpty())
                    ? paramMode.trim().toLowerCase()
                    : "csv";
            this.csvFilename = normalizeRelativeCsvPath(csvFilename);
            this.threadGroupName = (threadGroupName != null && !threadGroupName.trim().isEmpty())
                    ? threadGroupName.trim()
                    : "SCR01";
            this.detectSameValueTokens = detectSameValueTokens;
            this.includeHostsCsv = includeHostsCsv != null ? includeHostsCsv.trim() : "";
            this.excludeHostsCsv = excludeHostsCsv != null ? excludeHostsCsv.trim() : "";
            this.excludeMethodsCsv = excludeMethodsCsv != null ? excludeMethodsCsv.trim() : "";
        }
    }

    private static String normalizeRelativeCsvPath(String raw) {
        if (raw == null || raw.trim().isEmpty()) {
            return "data/users.csv";
        }
        String norm = raw.trim().replace('\\', '/');
        if (norm.startsWith("${dp_filepath}/")) {
            norm = norm.substring("${dp_filepath}/".length());
        } else if (norm.startsWith("${dp_filepath}")) {
            norm = norm.substring("${dp_filepath}".length());
        }
        if (norm.startsWith("./")) {
            norm = norm.substring(2);
        }
        while (norm.startsWith("/")) {
            norm = norm.substring(1);
        }
        return norm.isEmpty() ? "data/users.csv" : norm;
    }

    private static String yamlQuote(String raw) {
        return "\"" + raw.replace("\\", "\\\\").replace("\"", "\\\"")
                .replace("\r", "").replace("\n", "") + "\"";
    }

    public static final class RunResult {
        public final int exitCode;
        public final File finalJmx;
        public final File usersCsv;
        public final List<String> outputLines;

        public RunResult(int exitCode, File finalJmx, File usersCsv, List<String> outputLines) {
            this.exitCode = exitCode;
            this.finalJmx = finalJmx;
            this.usersCsv = usersCsv;
            this.outputLines = outputLines;
        }
    }

    private CorrelateIQRunner() {}

    public static void savePreferredExecutable(File exe) {
        if (exe != null) {
            PREFS.put(PREF_EXE_KEY, exe.getAbsolutePath());
        }
    }

    private static File findExeInDir(File rootDir) {
        if (rootDir == null || !rootDir.isDirectory()) {
            return null;
        }
        File[] subCandidates = new File[] {
            new File(rootDir, ".venv" + File.separator + "Scripts" + File.separator + "correlateiq.exe"),
            new File(rootDir, ".venv" + File.separator + "bin" + File.separator + "correlateiq"),
            new File(rootDir, "Scripts" + File.separator + "correlateiq.exe"),
            new File(rootDir, "bin" + File.separator + "correlateiq"),
            new File(rootDir, "correlateiq.exe"),
            new File(rootDir, "correlateiq")
        };
        for (File f : subCandidates) {
            if (f.isFile()) {
                return f;
            }
        }
        return null;
    }

    public static File resolveExecutableFromInput(File candidate) {
        if (candidate == null) {
            return null;
        }
        if (candidate.isFile()) {
            return candidate;
        }
        if (candidate.isDirectory()) {
            return findExeInDir(candidate);
        }
        return null;
    }

    private static File scanFolderRecursive(File baseDir, int remainingDepth, boolean insideMatched) {
        if (baseDir == null || !baseDir.isDirectory()) {
            return null;
        }
        File direct = findExeInDir(baseDir);
        if (direct != null) {
            return direct;
        }
        if (remainingDepth <= 0) {
            return null;
        }
        File[] children = baseDir.listFiles();
        if (children == null) {
            return null;
        }
        for (File child : children) {
            if (!child.isDirectory()) {
                continue;
            }
            String lower = child.getName().toLowerCase();
            if (lower.startsWith(".") || "node_modules".equals(lower)) {
                continue;
            }
            boolean nameMatches = lower.contains("corrai") || lower.contains("correlate");
            if (nameMatches || insideMatched) {
                File found = scanFolderRecursive(child, remainingDepth - 1, nameMatches);
                if (found != null) {
                    return found;
                }
            }
        }
        return null;
    }

    public static File scanFolderForCorrelateIq(File baseDir) {
        return scanFolderRecursive(baseDir, 3, false);
    }

    public static File findDefaultExecutable() {
        String saved = PREFS.get(PREF_EXE_KEY, "");
        if (!saved.isEmpty()) {
            File f = resolveExecutableFromInput(new File(saved));
            if (f != null && f.isFile()) {
                return f;
            }
        }
        String envBin = System.getenv("CORRELATEIQ_BIN");
        if (envBin != null && !envBin.trim().isEmpty()) {
            File f = resolveExecutableFromInput(new File(envBin.trim()));
            if (f != null && f.isFile()) {
                return f;
            }
        }
        String userHome = System.getProperty("user.home", "");
        String userDir = System.getProperty("user.dir", "");
        List<File> searchBases = new ArrayList<File>();
        if (!userDir.isEmpty()) {
            searchBases.add(new File(userDir));
        }
        searchBases.add(new File("C:\\CorrAI2"));
        searchBases.add(new File("D:\\CorrAI2"));
        if (!userHome.isEmpty()) {
            searchBases.add(new File(userHome, "Downloads"));
            searchBases.add(new File(userHome, "Desktop"));
            searchBases.add(new File(userHome, "OneDrive" + File.separator + "Downloads"));
            searchBases.add(new File(userHome, "OneDrive" + File.separator + "Desktop"));
            searchBases.add(new File(userHome, "Documents"));
            searchBases.add(new File(userHome, "OneDrive" + File.separator + "Documents"));
            searchBases.add(new File(userHome));
        }
        File[] roots = File.listRoots();
        if (roots != null) {
            for (File root : roots) {
                searchBases.add(root);
            }
        }

        for (File base : searchBases) {
            File found = scanFolderForCorrelateIq(base);
            if (found != null) {
                return found;
            }
        }
        String pathEnv = System.getenv("PATH");
        if (pathEnv != null) {
            String[] dirs = pathEnv.split(File.pathSeparator);
            for (String dir : dirs) {
                for (String name : Arrays.asList("correlateiq.exe", "correlateiq")) {
                    File f = new File(dir, name);
                    if (f.isFile()) {
                        return f;
                    }
                }
            }
        }
        return new File(
                (userHome.isEmpty() ? "C:\\CorrAI2"
                        : userHome + File.separator + "Downloads" + File.separator + "CorrAI2")
                        + File.separator + ".venv" + File.separator + "Scripts"
                        + File.separator + "correlateiq.exe");
    }

    public static List<String> buildCommand(RequestSpec spec, File tempConfigFile) {
        List<String> cmd = new ArrayList<String>();
        cmd.add(spec.executable.getAbsolutePath());
        cmd.add("run");
        cmd.add("--run1");
        cmd.add(spec.run1Xml.getAbsolutePath());
        if (spec.run2Xml != null && spec.run2Xml.isFile()) {
            cmd.add("--run2");
            cmd.add(spec.run2Xml.getAbsolutePath());
        }
        if (spec.inputsCsv != null && spec.inputsCsv.isFile()) {
            cmd.add("--inputs");
            cmd.add(spec.inputsCsv.getAbsolutePath());
        }
        if (spec.recordedJmx != null && spec.recordedJmx.isFile()) {
            cmd.add("--jmx");
            cmd.add(spec.recordedJmx.getAbsolutePath());
        }
        if (tempConfigFile != null && tempConfigFile.isFile()) {
            cmd.add("--config");
            cmd.add(tempConfigFile.getAbsolutePath());
        }
        cmd.add(spec.detectSameValueTokens ? "--same-value" : "--no-same-value");
        cmd.add("--out");
        cmd.add(spec.outputDir.getAbsolutePath());
        return cmd;
    }

    private static List<String> splitCsv(String raw) {
        List<String> out = new ArrayList<String>();
        if (raw == null || raw.trim().isEmpty()) {
            return out;
        }
        for (String part : raw.split("[,;\\r\\n]+")) {
            String t = part.trim();
            if (t.length() >= 2 && ((t.startsWith("\"") && t.endsWith("\""))
                    || (t.startsWith("'") && t.endsWith("'")))) {
                t = t.substring(1, t.length() - 1).trim();
            }
            if (!t.isEmpty()) {
                out.add(t);
            }
        }
        return out;
    }

    private static void appendYamlList(StringBuilder sb, String key, List<String> items) {
        sb.append("  ").append(key).append(":\n");
        if (items.isEmpty()) {
            sb.deleteCharAt(sb.length() - 1);
            sb.append(" []\n");
            return;
        }
        for (String item : items) {
            sb.append("    - ").append(yamlQuote(item)).append("\n");
        }
    }

    private static File writeTempConfigIfNeeded(RequestSpec spec) throws IOException {
        List<String> incHosts = splitCsv(spec.includeHostsCsv);
        List<String> excHosts = splitCsv(spec.excludeHostsCsv);
        List<String> excMethods = splitCsv(spec.excludeMethodsCsv);
        boolean hasFilterOverrides = !incHosts.isEmpty() || !excHosts.isEmpty()
                || (!spec.excludeMethodsCsv.isEmpty()
                        && !"OPTIONS".equalsIgnoreCase(spec.excludeMethodsCsv));
        boolean needsConfig = "udv".equals(spec.paramMode)
                || !"data/users.csv".equals(spec.csvFilename)
                || !"SCR01".equals(spec.threadGroupName)
                || hasFilterOverrides;
        if (!needsConfig) {
            return null;
        }
        File tempConfig = Files.createTempFile("correlateiq-cfg-", ".yaml").toFile();
        StringBuilder yaml = new StringBuilder();
        yaml.append("naming:\n")
                .append("  thread_group_name: ").append(yamlQuote(spec.threadGroupName)).append("\n")
                .append("parameterization:\n")
                .append("  mode: ").append(yamlQuote(spec.paramMode)).append("\n")
                .append("  csv_filename: ").append(yamlQuote(spec.csvFilename)).append("\n");
        if (hasFilterOverrides) {
            yaml.append("filters:\n");
            if (!incHosts.isEmpty()) {
                appendYamlList(yaml, "include_hosts", incHosts);
            }
            if (!excHosts.isEmpty()) {
                appendYamlList(yaml, "exclude_hosts", excHosts);
            }
            if (!excMethods.isEmpty()) {
                appendYamlList(yaml, "exclude_methods", excMethods);
            }
        }
        Files.write(tempConfig.toPath(), yaml.toString().getBytes(StandardCharsets.UTF_8));
        return tempConfig;
    }

    public static List<String> inspectFilters(
            RequestSpec spec, Consumer<String> lineSink)
            throws IOException, InterruptedException {
        if (spec.executable == null || !spec.executable.isFile()) {
            throw new IOException("CorrelateIQ executable not found: "
                    + (spec.executable != null ? spec.executable.getAbsolutePath() : "null"));
        }
        if (spec.run1Xml == null || !spec.run1Xml.isFile()) {
            throw new IOException("Run 1 XML JTL file not found.");
        }
        File tempConfig = writeTempConfigIfNeeded(spec);
        List<String> outputLines = new ArrayList<String>();
        try {
            List<String> cmd = new ArrayList<String>();
            cmd.add(spec.executable.getAbsolutePath());
            cmd.add("inspect-filters");
            cmd.add("--run1");
            cmd.add(spec.run1Xml.getAbsolutePath());
            if (spec.run2Xml != null && spec.run2Xml.isFile()) {
                cmd.add("--run2");
                cmd.add(spec.run2Xml.getAbsolutePath());
            }
            if (tempConfig != null && tempConfig.isFile()) {
                cmd.add("--config");
                cmd.add(tempConfig.getAbsolutePath());
            }
            ProcessBuilder pb = new ProcessBuilder(cmd);
            pb.redirectErrorStream(true);
            Process proc = pb.start();
            BufferedReader reader = new BufferedReader(
                    new InputStreamReader(proc.getInputStream(), StandardCharsets.UTF_8));
            String line;
            while ((line = reader.readLine()) != null) {
                outputLines.add(line);
                if (lineSink != null) {
                    lineSink.accept(line);
                }
            }
            int code = proc.waitFor();
            if (code != 0) {
                throw new IOException("inspect-filters exited with code " + code);
            }
            return outputLines;
        } finally {
            if (tempConfig != null && tempConfig.exists()) {
                tempConfig.delete();
            }
        }
    }

    public static RunResult execute(RequestSpec spec, Consumer<String> lineSink)
            throws IOException, InterruptedException {
        if (spec.executable == null || !spec.executable.isFile()) {
            throw new IOException("CorrelateIQ executable not found: "
                    + (spec.executable != null ? spec.executable.getAbsolutePath() : "null"));
        }
        if (spec.run1Xml == null || !spec.run1Xml.isFile()) {
            throw new IOException("Run 1 XML JTL file not found.");
        }
        if (spec.run2Xml != null && !spec.run2Xml.isFile()) {
            throw new IOException("Run 2 XML JTL file not found: "
                    + spec.run2Xml.getAbsolutePath());
        }
        if (!spec.outputDir.exists() && !spec.outputDir.mkdirs()) {
            throw new IOException("Could not create output folder: "
                    + spec.outputDir.getAbsolutePath());
        }

        File tempConfig = writeTempConfigIfNeeded(spec);

        List<String> outputLines = new ArrayList<String>();
        try {
            List<String> cmd = buildCommand(spec, tempConfig);
            ProcessBuilder pb = new ProcessBuilder(cmd);
            pb.redirectErrorStream(true);
            Process proc = pb.start();

            BufferedReader reader = new BufferedReader(
                    new InputStreamReader(proc.getInputStream(), StandardCharsets.UTF_8));
            String line;
            while ((line = reader.readLine()) != null) {
                outputLines.add(line);
                if (lineSink != null) {
                    lineSink.accept(line);
                }
            }
            int code = proc.waitFor();
            File enhancedDir = new File(spec.outputDir, "enhanced script");
            File finalJmx = new File(enhancedDir, "final.jmx");
            Path enhancedPath = enhancedDir.toPath().toAbsolutePath().normalize();
            Path resolvedCsv = enhancedPath.resolve(spec.csvFilename).normalize();
            if (!resolvedCsv.startsWith(enhancedPath)) {
                throw new IOException("CSV filename escapes output directory: " + spec.csvFilename);
            }
            File usersCsv = resolvedCsv.toFile();
            return new RunResult(code, finalJmx, usersCsv, outputLines);
        } finally {
            if (tempConfig != null && tempConfig.exists()) {
                tempConfig.delete();
            }
        }
    }
}
