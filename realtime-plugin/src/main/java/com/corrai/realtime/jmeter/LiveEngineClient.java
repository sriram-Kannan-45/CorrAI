package com.corrai.realtime.jmeter;

import com.corrai.realtime.jmeter.CliLocator.ResolvedCommand;
import com.corrai.realtime.jmeter.LiveModels.LiveSamplePayload;
import com.corrai.realtime.jmeter.LiveModels.RealtimeFilterConfig;
import com.corrai.realtime.jmeter.LiveModels.SampleAnalysisResponse;
import com.corrai.realtime.jmeter.LiveModels.WorkerResponse;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.BufferedReader;
import java.io.BufferedWriter;
import java.io.Closeable;
import java.io.File;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.OutputStreamWriter;
import java.nio.charset.StandardCharsets;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Deque;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.Callable;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import java.util.function.Consumer;

/**
 * Persistent NDJSON IPC client managing {@code correlateiq live-worker} over stdin/stdout.
 */
public final class LiveEngineClient implements Closeable {

    private static final int STARTUP_TIMEOUT_SECONDS = 25;
    private static final int MAX_STDERR_LINES = 80;

    private final ObjectMapper mapper = new ObjectMapper();
    private final Object ioLock = new Object();
    private final Deque<String> recentStderr = new ArrayDeque<>();
    private final Consumer<String> stderrConsumer;

    private Process process;
    private BufferedWriter stdinWriter;
    private BufferedReader stdoutReader;
    private Thread stderrThread;
    private ExecutorService readExecutor;
    private volatile boolean sessionActive;
    private String executableDisplay = "";

    public LiveEngineClient(Consumer<String> stderrConsumer) {
        this.stderrConsumer = stderrConsumer;
    }

    public boolean isRunning() {
        Process p = this.process;
        return p != null && p.isAlive() && sessionActive;
    }

    public String getExecutableDisplay() {
        return executableDisplay;
    }

    public synchronized void start(
            File exeOverride, File configFile, RealtimeFilterConfig filterConfig)
            throws IOException {
        shutdown();

        ResolvedCommand resolved = CliLocator.buildLiveWorkerCommand(exeOverride, configFile);
        this.executableDisplay = resolved.executable.getAbsolutePath();

        ProcessBuilder pb = new ProcessBuilder(resolved.command);
        pb.directory(resolved.workingDirectory);
        pb.environment().put("PYTHONUNBUFFERED", "1");
        pb.environment().put("PYTHONIOENCODING", "utf-8");

        this.process = pb.start();
        this.stdinWriter =
                new BufferedWriter(
                        new OutputStreamWriter(
                                this.process.getOutputStream(), StandardCharsets.UTF_8));
        this.stdoutReader =
                new BufferedReader(
                        new InputStreamReader(
                                this.process.getInputStream(), StandardCharsets.UTF_8));
        this.readExecutor =
                Executors.newSingleThreadExecutor(
                        r -> {
                            Thread t = new Thread(r, "CorrAI-LiveWorker-Reader");
                            t.setDaemon(true);
                            return t;
                        });

        startStderrPump(this.process);

        JsonNode readyFrame = readJsonLineWithTimeout(STARTUP_TIMEOUT_SECONDS);
        if (readyFrame == null || !"ready".equals(readyFrame.path("type").asText())) {
            String errTail = formatRecentStderr();
            shutdown();
            throw new IOException(
                    "Python live-worker failed to emit ready handshake."
                            + (errTail.isEmpty() ? "" : " Details: " + errTail));
        }

        Map<String, Object> startMsg = new LinkedHashMap<>();
        startMsg.put("type", "start_session");
        if (filterConfig != null) {
            startMsg.put("config_overrides", filterConfig.toConfigOverrides());
        }
        WorkerResponse started = exchange(startMsg, WorkerResponse.class);
        if (!"session_started".equals(started.type)) {
            shutdown();
            throw new IOException(
                    "Unexpected start_session response from live-worker: " + started.type);
        }
        this.sessionActive = true;
    }

    public SampleAnalysisResponse processSample(LiveSamplePayload sample) throws IOException {
        Map<String, Object> msg = new LinkedHashMap<>();
        msg.put("type", "process_sample");
        msg.put("sample", sample);
        return exchange(msg, SampleAnalysisResponse.class);
    }

    public WorkerResponse ping() throws IOException {
        Map<String, Object> msg = new LinkedHashMap<>();
        msg.put("type", "ping");
        return exchange(msg, WorkerResponse.class);
    }

    public WorkerResponse exportReports(File outDir) throws IOException {
        Map<String, Object> msg = new LinkedHashMap<>();
        msg.put("type", "export_reports");
        msg.put("out_dir", outDir.getAbsolutePath());
        return exchange(msg, WorkerResponse.class);
    }

    public WorkerResponse revertCorrelation(String correlationId) throws IOException {
        Map<String, Object> msg = new LinkedHashMap<>();
        msg.put("type", "revert_correlation");
        msg.put("correlation_id", correlationId == null ? "" : correlationId);
        return exchange(msg, WorkerResponse.class);
    }

    public WorkerResponse stopSession() throws IOException {
        synchronized (ioLock) {
            if (process == null || !process.isAlive()) {
                sessionActive = false;
                WorkerResponse res = new WorkerResponse();
                res.type = "session_stopped";
                return res;
            }
            Map<String, Object> msg = new LinkedHashMap<>();
            msg.put("type", "stop_session");
            WorkerResponse res = exchangeLocked(msg, WorkerResponse.class);
            sessionActive = false;
            return res;
        }
    }

    public void shutdown() {
        sessionActive = false;
        synchronized (ioLock) {
            Process p = this.process;
            if (p != null) {
                try {
                    if (p.isAlive() && stdinWriter != null) {
                        Map<String, Object> msg = new LinkedHashMap<>();
                        msg.put("type", "shutdown");
                        stdinWriter.write(mapper.writeValueAsString(msg));
                        stdinWriter.write('\n');
                        stdinWriter.flush();
                        p.waitFor(2, TimeUnit.SECONDS);
                    }
                } catch (Exception ignored) {
                    // Best-effort graceful shutdown
                }
                if (p.isAlive()) {
                    p.destroyForcibly();
                }
            }
            closeQuietly(stdinWriter);
            closeQuietly(stdoutReader);
            this.stdinWriter = null;
            this.stdoutReader = null;
            this.process = null;
            if (this.readExecutor != null) {
                this.readExecutor.shutdownNow();
                this.readExecutor = null;
            }
        }
    }

    @Override
    public void close() {
        shutdown();
    }

    public List<String> getRecentStderr() {
        synchronized (recentStderr) {
            return new ArrayList<>(recentStderr);
        }
    }

    private <T> T exchange(Map<String, Object> msg, Class<T> responseClass) throws IOException {
        synchronized (ioLock) {
            return exchangeLocked(msg, responseClass);
        }
    }

    private <T> T exchangeLocked(Map<String, Object> msg, Class<T> responseClass)
            throws IOException {
        if (process == null || !process.isAlive() || stdinWriter == null || stdoutReader == null) {
            throw new IOException("CorrAI live-worker process is not running.");
        }
        String jsonLine = mapper.writeValueAsString(msg);
        stdinWriter.write(jsonLine);
        stdinWriter.write('\n');
        stdinWriter.flush();

        JsonNode tree = readJsonLineWithTimeout(STARTUP_TIMEOUT_SECONDS);
        if (tree == null) {
            throw new IOException(
                    "CorrAI live-worker closed stdout unexpectedly."
                            + (formatRecentStderr().isEmpty()
                                    ? ""
                                    : " Stderr: " + formatRecentStderr()));
        }
        if ("error".equals(tree.path("type").asText())) {
            throw new IOException(
                    "CorrAI worker error: " + tree.path("message").asText("Unknown error"));
        }
        return mapper.treeToValue(tree, responseClass);
    }

    private JsonNode readJsonLineWithTimeout(int timeoutSeconds) throws IOException {
        ExecutorService exec = this.readExecutor;
        BufferedReader reader = this.stdoutReader;
        if (exec == null || reader == null) {
            return null;
        }
        Callable<String> readTask =
                () -> {
                    String line;
                    while ((line = reader.readLine()) != null) {
                        String trimmed = line.trim();
                        if (!trimmed.isEmpty()) {
                            return trimmed;
                        }
                    }
                    return null;
                };
        Future<String> future = exec.submit(readTask);
        try {
            String line = future.get(timeoutSeconds, TimeUnit.SECONDS);
            if (line == null) {
                return null;
            }
            return mapper.readTree(line);
        } catch (TimeoutException te) {
            future.cancel(true);
            sessionActive = false;
            Process timedOutProc = this.process;
            if (timedOutProc != null && timedOutProc.isAlive()) {
                timedOutProc.destroyForcibly();
            }
            throw new IOException(
                    "Timed out waiting for live-worker response (" + timeoutSeconds + "s).");
        } catch (InterruptedException ie) {
            Thread.currentThread().interrupt();
            throw new IOException("Interrupted waiting for live-worker response.", ie);
        } catch (ExecutionException ee) {
            Throwable cause = ee.getCause();
            if (cause instanceof IOException) {
                throw (IOException) cause;
            }
            throw new IOException("Error reading live-worker output", cause);
        }
    }

    private void startStderrPump(Process p) {
        this.stderrThread =
                new Thread(
                        () -> {
                            try (BufferedReader err =
                                    new BufferedReader(
                                            new InputStreamReader(
                                                    p.getErrorStream(), StandardCharsets.UTF_8))) {
                                String line;
                                while ((line = err.readLine()) != null) {
                                    synchronized (recentStderr) {
                                        if (recentStderr.size() >= MAX_STDERR_LINES) {
                                            recentStderr.removeFirst();
                                        }
                                        recentStderr.addLast(line);
                                    }
                                    if (stderrConsumer != null) {
                                        stderrConsumer.accept(line);
                                    }
                                }
                            } catch (IOException ignored) {
                                // Process terminated
                            }
                        },
                        "CorrAI-LiveWorker-Stderr");
        this.stderrThread.setDaemon(true);
        this.stderrThread.start();
    }

    private String formatRecentStderr() {
        List<String> lines = getRecentStderr();
        if (lines.isEmpty()) {
            return "";
        }
        int start = Math.max(0, lines.size() - 5);
        return String.join(" | ", lines.subList(start, lines.size()));
    }

    private static void closeQuietly(Closeable closeable) {
        if (closeable != null) {
            try {
                closeable.close();
            } catch (IOException ignored) {
                // Ignore
            }
        }
    }
}
