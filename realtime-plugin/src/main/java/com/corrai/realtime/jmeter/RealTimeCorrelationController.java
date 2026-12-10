package com.corrai.realtime.jmeter;

import com.corrai.realtime.jmeter.LiveModels.CorrelationSummary;
import com.corrai.realtime.jmeter.LiveModels.ExtractorSpec;
import com.corrai.realtime.jmeter.LiveModels.LiveSamplePayload;
import com.corrai.realtime.jmeter.LiveModels.ParameterSpec;
import com.corrai.realtime.jmeter.LiveModels.RealtimeFilterConfig;
import com.corrai.realtime.jmeter.LiveModels.ReplacementSpec;
import com.corrai.realtime.jmeter.LiveModels.SampleAnalysisResponse;
import com.corrai.realtime.jmeter.LiveModels.WorkerResponse;
import com.corrai.realtime.jmeter.LiveTreeMutator.ApplyOutcome;
import com.corrai.realtime.jmeter.LiveTreeMutator.LiveSessionState;
import com.corrai.realtime.jmeter.LiveTreeMutator.MutationRecord;
import java.awt.event.ActionEvent;
import java.io.File;
import java.io.IOException;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.Enumeration;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import javax.swing.SwingUtilities;
import javax.swing.Timer;
import javax.swing.event.TreeModelEvent;
import javax.swing.event.TreeModelListener;
import org.apache.jmeter.control.LoopController;
import org.apache.jmeter.exceptions.IllegalUserActionException;
import org.apache.jmeter.gui.GuiPackage;
import org.apache.jmeter.gui.JMeterGUIComponent;
import org.apache.jmeter.gui.tree.JMeterTreeModel;
import org.apache.jmeter.gui.tree.JMeterTreeNode;
import org.apache.jmeter.protocol.http.control.CacheManager;
import org.apache.jmeter.protocol.http.control.CookieManager;
import org.apache.jmeter.protocol.http.control.RecordingController;
import org.apache.jmeter.protocol.http.proxy.ProxyControl;
import org.apache.jmeter.protocol.http.proxy.gui.ProxyControlGui;
import org.apache.jmeter.protocol.http.sampler.HTTPSamplerBase;
import org.apache.jmeter.samplers.SampleResult;
import org.apache.jmeter.testelement.TestElement;
import org.apache.jmeter.testelement.TestPlan;
import org.apache.jmeter.threads.ThreadGroup;

/**
 * Coordinates one-click HTTP(S) recording, auto-arming of JMeter's {@link ProxyControl},
 * asynchronous live analysis with {@link LiveEngineClient}, and incremental {@link JMeterTreeModel} updates.
 */
public final class RealTimeCorrelationController {

    /**
     * Observer notified on UI/state updates.
     */
    public interface Listener {
        void onStateChanged();

        void onCorrelationUpdated(CorrelationSummary summary);

        void onLogMessage(String line);

        void onError(String message, Throwable error);
    }

    /**
     * Holds the ensured JMeter recording structure nodes created/reused by one-click Start.
     */
    public static final class RecordingPlanSetup {
        public final JMeterTreeNode testPlanNode;
        public final JMeterTreeNode threadGroupNode;
        public final JMeterTreeNode recordingControllerNode;
        public final JMeterTreeNode proxyNode;
        public final ProxyControl proxyControl;

        public RecordingPlanSetup(
                JMeterTreeNode testPlanNode,
                JMeterTreeNode threadGroupNode,
                JMeterTreeNode recordingControllerNode,
                JMeterTreeNode proxyNode,
                ProxyControl proxyControl) {
            this.testPlanNode = testPlanNode;
            this.threadGroupNode = threadGroupNode;
            this.recordingControllerNode = recordingControllerNode;
            this.proxyNode = proxyNode;
            this.proxyControl = proxyControl;
        }
    }

    private static final org.slf4j.Logger LOG =
            org.slf4j.LoggerFactory.getLogger(RealTimeCorrelationController.class);

    private static final RealTimeCorrelationController INSTANCE =
            new RealTimeCorrelationController();

    private final LiveEngineClient engineClient;
    private final LiveTreeMutator mutator = new LiveTreeMutator();
    private final SampleTreeCoordinator coordinator;
    private final List<Listener> listeners = new CopyOnWriteArrayList<>();
    private final List<MutationRecord> mutationHistory =
            java.util.Collections.synchronizedList(new ArrayList<>());
    private final LiveTreeMutator.LiveSessionState liveSessionState =
            new LiveTreeMutator.LiveSessionState();
    private final Map<String, CorrelationSummary> correlationsById =
            java.util.Collections.synchronizedMap(new LinkedHashMap<>());
    private final Map<String, ParameterSpec> parametersById =
            java.util.Collections.synchronizedMap(new LinkedHashMap<>());
    private final Map<String, String> sampleLabelsById =
            java.util.Collections.synchronizedMap(new LinkedHashMap<>());
    private final List<String> logBuffer =
            java.util.Collections.synchronizedList(new ArrayList<>());

    private final AtomicBoolean armedOnStartup = new AtomicBoolean(false);
    private volatile boolean autoEnabled = true;
    private volatile boolean recordingActive = false;
    private volatile boolean stopInProgress = false;
    private volatile int activeProxyPort = 8888;
    private volatile int keptCount = 0;
    private volatile int filteredCount = 0;
    private volatile File exeOverride;
    private volatile File configOverride;
    private volatile RealtimeFilterConfig filterConfig =
            RealtimeFilterConfig.loadSavedDefaults();
    private volatile JMeterTreeModel activeTreeModel;
    private volatile ProxyControl activeProxyControl;
    private volatile ExecutorService analysisExecutor;
    private volatile long ignoreWatcherStopUntilMs = 0L;
    private final Object engineStartLock = new Object();
    private Timer proxyWatcherTimer;

    private final java.util.Set<JMeterTreeNode> attachingProxyNodes =
            java.util.Collections.synchronizedSet(
                    java.util.Collections.newSetFromMap(new java.util.IdentityHashMap<>()));
    private JMeterTreeModel hookedTreeModel;

    private RealTimeCorrelationController() {
        this.engineClient = new LiveEngineClient(line -> appendLog("[py] " + line));
        this.coordinator =
                new SampleTreeCoordinator(
                        (payload, node) -> enqueuePairedSample(payload, node));
        Runtime.getRuntime()
                .addShutdownHook(
                        new Thread(
                                () -> {
                                    engineClient.shutdown();
                                },
                                "CorrAI-Worker-Shutdown"));
    }

    public static RealTimeCorrelationController getInstance() {
        return INSTANCE;
    }

    public void addListener(Listener l) {
        if (l != null && !listeners.contains(l)) {
            listeners.add(l);
        }
    }

    public void removeListener(Listener l) {
        listeners.remove(l);
    }

    public boolean isAutoEnabled() {
        return autoEnabled;
    }

    public void setAutoEnabled(boolean enabled) {
        this.autoEnabled = enabled;
        if (enabled && GuiPackage.getInstance() != null) {
            attachListenerToExistingRecorders(GuiPackage.getInstance().getTreeModel());
        }
        notifyStateChanged();
    }

    public boolean isRecordingActive() {
        return recordingActive;
    }

    public static boolean isProxyRunning(ProxyControl pc) {
        return pc != null && !pc.canRemove();
    }

    public int resolveConfiguredProxyPort() {
        GuiPackage gui = GuiPackage.getInstance();
        if (gui != null && gui.getTreeModel() != null) {
            List<JMeterTreeNode> proxies = gui.getTreeModel().getNodesOfType(ProxyControl.class);
            if (!proxies.isEmpty() && proxies.get(0).getUserObject() instanceof ProxyControl) {
                int p = ((ProxyControl) proxies.get(0).getUserObject()).getPort();
                if (p > 0) {
                    return p;
                }
            }
        }
        return activeProxyPort > 0 ? activeProxyPort : 8888;
    }

    public int getActiveProxyPort() {
        return activeProxyPort;
    }

    public int getKeptCount() {
        return keptCount;
    }

    public int getFilteredCount() {
        return filteredCount;
    }

    public List<CorrelationSummary> getCorrelationsSnapshot() {
        synchronized (correlationsById) {
            return new ArrayList<>(correlationsById.values());
        }
    }

    public List<ParameterSpec> getParametersSnapshot() {
        synchronized (parametersById) {
            return new ArrayList<>(parametersById.values());
        }
    }

    public LiveSessionState getLiveSessionState() {
        return liveSessionState;
    }

    public List<String> getLogsSnapshot() {
        synchronized (logBuffer) {
            return new ArrayList<>(logBuffer);
        }
    }

    public String getSampleLabel(String sampleId) {
        return sampleLabelsById.getOrDefault(sampleId, "");
    }

    public String formatUsedLabels(CorrelationSummary corr) {
        if (corr == null || corr.usedInRequests == null || corr.usedInRequests.isEmpty()) {
            return "-";
        }
        List<String> parts = new ArrayList<>();
        for (Integer idx : corr.usedInRequests) {
            if (idx != null) {
                parts.add("#" + idx);
            }
        }
        return String.join(", ", parts);
    }

    public File getExeOverride() {
        return exeOverride;
    }

    public void setExeOverride(File exeOverride) {
        this.exeOverride = exeOverride;
        if (exeOverride != null) {
            CliLocator.savePreferredExecutable(exeOverride);
        }
    }

    public RealtimeFilterConfig getFilterConfig() {
        return filterConfig;
    }

    public void setFilterConfig(RealtimeFilterConfig cfg) {
        if (cfg != null) {
            this.filterConfig = cfg;
            cfg.savePreferences();
        }
    }

    /**
     * Arms CorrAI inside JMeter on startup so clicking JMeter's own Recorder Start also
     * triggers live auto-correlation automatically.
     */
    public void armOnJMeterStartup() {
        if (!armedOnStartup.compareAndSet(false, true)) {
            return;
        }
        if (java.awt.GraphicsEnvironment.isHeadless()) {
            return;
        }
        Runnable installHook =
                () -> {
                    final int[] ticks = {0};
                    Timer waitTimer = new Timer(500, null);
                    waitTimer.addActionListener(
                            e -> {
                                GuiPackage gui = GuiPackage.getInstance();
                                if (gui != null && gui.getTreeModel() != null) {
                                    waitTimer.stop();
                                    hookGuiTreeModel(gui.getTreeModel());
                                } else if (++ticks[0] >= 120) {
                                    waitTimer.stop();
                                }
                            });
                    waitTimer.setRepeats(true);
                    waitTimer.start();
                };
        if (SwingUtilities.isEventDispatchThread()) {
            installHook.run();
        } else {
            SwingUtilities.invokeLater(installHook);
        }
    }

    private void hookGuiTreeModel(JMeterTreeModel treeModel) {
        if (treeModel == null || treeModel == hookedTreeModel) {
            return;
        }
        this.hookedTreeModel = treeModel;
        this.activeTreeModel = treeModel;

        treeModel.addTreeModelListener(
                new TreeModelListener() {
                    @Override
                    public void treeNodesInserted(TreeModelEvent e) {
                        Object[] children = e.getChildren();
                        if (children == null) {
                            return;
                        }
                        for (Object childObj : children) {
                            if (childObj instanceof JMeterTreeNode) {
                                inspectInsertedSubtree(treeModel, (JMeterTreeNode) childObj);
                            }
                        }
                    }

                    @Override
                    public void treeNodesChanged(TreeModelEvent e) {}

                    @Override
                    public void treeNodesRemoved(TreeModelEvent e) {}

                    @Override
                    public void treeStructureChanged(TreeModelEvent e) {
                        if (autoEnabled) {
                            SwingUtilities.invokeLater(
                                    () -> attachListenerToExistingRecorders(treeModel));
                        }
                    }
                });

        if (autoEnabled) {
            attachListenerToExistingRecorders(treeModel);
        }
        startProxyWatcher(treeModel);
    }

    private void startProxyWatcher(JMeterTreeModel treeModel) {
        if (java.awt.GraphicsEnvironment.isHeadless() || treeModel == null) {
            return;
        }
        Runnable startTimer =
                () -> {
                    if (proxyWatcherTimer != null && proxyWatcherTimer.isRunning()) {
                        return;
                    }
                    proxyWatcherTimer =
                            new Timer(
                                    250,
                                    e -> {
                                        if (autoEnabled) {
                                            attachListenerToExistingRecorders(treeModel);
                                        }
                                        ProxyControl running = findRunningProxy(treeModel);
                                        if (running != null
                                                && !recordingActive
                                                && autoEnabled
                                                && !stopInProgress) {
                                            activeProxyControl = running;
                                            if (running.getPort() > 0) {
                                                activeProxyPort = running.getPort();
                                            }
                                            onRecordingStarted(treeModel);
                                        } else if (running == null
                                                && recordingActive
                                                && System.currentTimeMillis()
                                                        >= ignoreWatcherStopUntilMs) {
                                            onRecordingStopped();
                                        }
                                    });
                    proxyWatcherTimer.setRepeats(true);
                    proxyWatcherTimer.start();
                };
        if (SwingUtilities.isEventDispatchThread()) {
            startTimer.run();
        } else {
            SwingUtilities.invokeLater(startTimer);
        }
    }

    private static ProxyControl findRunningProxy(JMeterTreeModel treeModel) {
        if (treeModel == null) {
            return null;
        }
        for (JMeterTreeNode node : treeModel.getNodesOfType(ProxyControl.class)) {
            Object obj = node.getUserObject();
            if (obj instanceof ProxyControl && isProxyRunning((ProxyControl) obj)) {
                return (ProxyControl) obj;
            }
        }
        return null;
    }

    /**
     * One-click Start: automatically provisions ThreadGroup, CookieManager, CacheManager,
     * RecordingController, HTTP(S) Test Script Recorder, and CorrAI Listener, starts the
     * Python live worker, and starts JMeter's recording proxy on {@code port}.
     */
    public RecordingPlanSetup startRecordingOneClick(
            int port, File exeFile, RealtimeFilterConfig cfg) throws Exception {
        if (recordingActive) {
            throw new IllegalStateException("Recording is already running.");
        }
        GuiPackage gui = GuiPackage.getInstance();
        if (gui == null || gui.getTreeModel() == null) {
            throw new IllegalStateException("JMeter GUI Test Plan is not ready yet.");
        }
        JMeterTreeModel treeModel = gui.getTreeModel();
        hookGuiTreeModel(treeModel);

        this.activeProxyPort = port > 0 ? port : 8888;
        if (exeFile != null) {
            setExeOverride(exeFile);
        }
        if (cfg != null) {
            setFilterConfig(cfg);
        }
        this.autoEnabled = true;

        final RecordingPlanSetup[] setupHolder = new RecordingPlanSetup[1];
        LiveTreeMutator.runOnTreeThread(
                () -> {
                    try {
                        setupHolder[0] = ensureRecordingPlanSetup(treeModel, this.activeProxyPort);
                    } catch (IllegalUserActionException ex) {
                        throw new RuntimeException(ex);
                    }
                });
        RecordingPlanSetup setup = setupHolder[0];
        this.activeProxyControl = setup.proxyControl;
        this.activeTreeModel = treeModel;

        clearSessionData();
        synchronized (engineStartLock) {
            mutator.stashRecordingConflictingUdvs(treeModel, liveSessionState);
            appendLog("Starting Python CorrAI real-time engine...");
            engineClient.start(exeOverride, configOverride, filterConfig);
            appendLog("Connected to Python engine (" + engineClient.getExecutableDisplay() + ")");

            ensureAnalysisExecutor();
            this.recordingActive = true;
            this.stopInProgress = false;
        }

        try {
            if (isProxyRunning(setup.proxyControl)) {
                int runningPort = setup.proxyControl.getPort();
                if (runningPort > 0) {
                    this.activeProxyPort = runningPort;
                }
                appendLog(
                        "Attached to already-running JMeter HTTP(S) Test Script Recorder on port "
                                + this.activeProxyPort
                                + " \u2014 record normally with your Transaction Controllers.");
            } else {
                GuiPackage g = GuiPackage.getInstance();
                if (g != null && g.getMainFrame() != null) {
                    ignoreWatcherStopUntilMs = System.currentTimeMillis() + 15_000L;
                    SwingUtilities.invokeLater(
                            () -> startProxyViaJMeterGui(setup.proxyControl, this.activeProxyPort));
                    appendLog(
                            "Starting JMeter HTTP(S) Test Script Recorder (port "
                                    + this.activeProxyPort
                                    + ")...");
                } else {
                    if (setup.proxyControl.getPort() != this.activeProxyPort) {
                        setup.proxyControl.setPort(this.activeProxyPort);
                    }
                    setup.proxyControl.startProxy();
                    appendLog(
                            "JMeter HTTP(S) Test Script Recorder started on port "
                                    + this.activeProxyPort);
                }
            }
        } catch (Throwable ex) {
            this.recordingActive = false;
            engineClient.shutdown();
            if (ex instanceof Exception) {
                throw (Exception) ex;
            }
            throw new RuntimeException(ex);
        }

        notifyStateChanged();
        return setup;
    }

    private void startProxyViaJMeterGui(ProxyControl pc, int port) {
        try {
            GuiPackage g = GuiPackage.getInstance();
            if (g == null) {
                pc.startProxy();
                notifyStateChanged();
                return;
            }
            g.updateCurrentNode();
            if (isProxyRunning(pc)) {
                this.activeProxyPort = pc.getPort() > 0 ? pc.getPort() : port;
                appendLog(
                        "Attached to running HTTP(S) Test Script Recorder on port "
                                + this.activeProxyPort);
                notifyStateChanged();
                return;
            }
            JMeterGUIComponent guiComp = g.getGui(pc);
            if (guiComp instanceof ProxyControlGui) {
                if (port > 0 && pc.getPort() != port) {
                    pc.setPort(port);
                    guiComp.configure(pc);
                }
                ((ProxyControlGui) guiComp)
                        .actionPerformed(
                                new ActionEvent(guiComp, ActionEvent.ACTION_PERFORMED, "start"));
                if (isProxyRunning(pc)) {
                    this.activeProxyPort = pc.getPort() > 0 ? pc.getPort() : port;
                    appendLog(
                            "JMeter HTTP(S) Test Script Recorder + Recorder window active on port "
                                    + this.activeProxyPort
                                    + ".");
                } else {
                    appendLog(
                            "JMeter Recorder did not start (check Target Controller / port / Root CA dialog).");
                    onRecordingStopped();
                }
            } else {
                if (port > 0 && pc.getPort() != port) {
                    pc.setPort(port);
                }
                pc.startProxy();
                appendLog("JMeter HTTP(S) Test Script Recorder started on port " + pc.getPort());
            }
            notifyStateChanged();
        } catch (Throwable ex) {
            appendLog("Failed to start JMeter Recorder: " + ex.getMessage());
            onRecordingStopped();
            notifyError("Could not start JMeter Recorder: " + ex.getMessage(), ex);
        } finally {
            ignoreWatcherStopUntilMs = 0L;
        }
    }

    public void stopRecordingOneClick() {
        stopInProgress = true;
        JMeterTreeModel model = this.activeTreeModel;
        if (model == null && GuiPackage.getInstance() != null) {
            model = GuiPackage.getInstance().getTreeModel();
        }
        final JMeterTreeModel finalModel = model;
        LiveTreeMutator.runOnTreeThread(
                () -> {
                    ProxyControl stoppedProxy = null;
                    if (activeProxyControl != null) {
                        stopSingleProxy(activeProxyControl);
                        stoppedProxy = activeProxyControl;
                    }
                    if (finalModel != null) {
                        for (JMeterTreeNode node : finalModel.getNodesOfType(ProxyControl.class)) {
                            Object userObj = node.getUserObject();
                            if (userObj instanceof ProxyControl && userObj != stoppedProxy) {
                                stopSingleProxy((ProxyControl) userObj);
                            }
                        }
                    }
                });
        if (recordingActive || engineClient.isRunning()) {
            onRecordingStopped();
        } else {
            stopInProgress = false;
        }
        appendLog("Recording stopped.");
        notifyStateChanged();
    }

    private static void stopSingleProxy(ProxyControl pc) {
        if (pc == null) {
            return;
        }
        try {
            GuiPackage g = GuiPackage.getInstance();
            if (g != null && g.getMainFrame() != null) {
                JMeterGUIComponent guiComp = g.getGui(pc);
                if (guiComp instanceof ProxyControlGui) {
                    ((ProxyControlGui) guiComp)
                            .actionPerformed(
                                    new ActionEvent(guiComp, ActionEvent.ACTION_PERFORMED, "stop"));
                    return;
                }
            }
        } catch (Exception ignored) {
            // Fall back to direct stopProxy
        }
        try {
            pc.stopProxy();
        } catch (Exception ignored) {
            // Ignore
        }
    }

    public void onRecordingStarted(JMeterTreeModel treeModel) {
        if (treeModel != null) {
            hookGuiTreeModel(treeModel);
            this.activeTreeModel = treeModel;
        }
        if (!autoEnabled || stopInProgress) {
            return;
        }
        synchronized (engineStartLock) {
            if (recordingActive) {
                return;
            }
            clearSessionData();
            mutator.stashRecordingConflictingUdvs(
                    this.activeTreeModel, liveSessionState);
            if (treeModel != null) {
                List<JMeterTreeNode> proxies = treeModel.getNodesOfType(ProxyControl.class);
                if (!proxies.isEmpty() && proxies.get(0).getUserObject() instanceof ProxyControl) {
                    ProxyControl pc = (ProxyControl) proxies.get(0).getUserObject();
                    activeProxyControl = pc;
                    if (pc.getPort() > 0) {
                        activeProxyPort = pc.getPort();
                    }
                }
            }
            ensureAnalysisExecutor();
            this.recordingActive = true;
            appendLog(
                    "JMeter Proxy active on port "
                            + activeProxyPort
                            + " \u2014 auto-starting CorrAI real-time correlation...");
        }
        ExecutorService exec = this.analysisExecutor;
        if (exec != null && !exec.isShutdown()) {
            exec.submit(this::ensureEngineStartedSafe);
        }
        notifyStateChanged();
    }

    private void ensureEngineStartedSafe() {
        try {
            ensureEngineStartedSync();
        } catch (Exception ex) {
            recordingActive = false;
            appendLog("ERROR starting CorrAI engine: " + ex.getMessage());
            notifyError("Failed to start CorrAI Python engine: " + ex.getMessage(), ex);
            notifyStateChanged();
        }
    }

    private void ensureEngineStartedSync() throws IOException {
        synchronized (engineStartLock) {
            if (!engineClient.isRunning()) {
                appendLog("Starting Python CorrAI real-time engine...");
                engineClient.start(exeOverride, configOverride, filterConfig);
                appendLog(
                        "Connected to Python engine (" + engineClient.getExecutableDisplay() + ")");
                appendLog("Real-time auto-correlation active.");
            }
        }
    }

    public void onRecordingStopped() {
        if (!recordingActive && !engineClient.isRunning()) {
            return;
        }
        recordingActive = false;
        ExecutorService exec = this.analysisExecutor;
        this.analysisExecutor = null;
        final JMeterTreeModel finalModel = this.activeTreeModel;
        final List<JMeterTreeNode> recordedSnapshot = coordinator.getRecordedSamplerNodesSnapshot();

        Thread stopThread =
                new Thread(
                        () -> {
                            if (exec != null) {
                                exec.shutdown();
                                try {
                                    exec.awaitTermination(8, TimeUnit.SECONDS);
                                } catch (InterruptedException ie) {
                                    Thread.currentThread().interrupt();
                                }
                            }
                            if (finalModel != null) {
                                try {
                                    int swept =
                                            mutator.finalizeSessionOnStop(
                                                    finalModel,
                                                    liveSessionState,
                                                    filterConfig,
                                                    recordedSnapshot);
                                    if (swept > 0) {
                                        appendLog(
                                                "Finalized script: removed "
                                                        + swept
                                                        + " residual static asset(s) & configured ThreadGroup/Defaults.");
                                    }
                                } catch (Exception ex) {
                                    appendLog("Warning finalizing recorded plan: " + ex.getMessage());
                                }
                            }
                            if (engineClient.isRunning()) {
                                try {
                                    WorkerResponse summary = engineClient.stopSession();
                                    appendLog(
                                            "Session ended: kept="
                                                    + summary.keptCount
                                                    + ", filtered="
                                                    + summary.filteredCount
                                                    + ", correlations="
                                                    + summary.correlationCount);
                                } catch (IOException ex) {
                                    appendLog("Warning stopping Python session: " + ex.getMessage());
                                }
                            }
                            stopInProgress = false;
                            notifyStateChanged();
                        },
                        "CorrAI-StopSession");
        stopThread.setDaemon(true);
        stopThread.start();
    }

    /** Test/CLI helper: synchronously run stop-time script finalization on the current tree model. */
    public int finalizeSessionNowForTest(JMeterTreeModel treeModel) {
        return mutator.finalizeSessionOnStop(
                treeModel,
                liveSessionState,
                filterConfig,
                coordinator.getRecordedSamplerNodesSnapshot());
    }

    public void onSampleOccurred(JMeterTreeModel treeModel, SampleResult result) {
        if (!autoEnabled || result == null) {
            return;
        }
        if (treeModel != null) {
            this.activeTreeModel = treeModel;
        }
        if (!recordingActive) {
            onRecordingStarted(treeModel);
            if (!recordingActive) {
                return;
            }
        }
        coordinator.onSampleOccurred(this.activeTreeModel, result);
    }

    public SampleAnalysisResponse processPairedSampleSync(
            JMeterTreeModel treeModel, LiveSamplePayload payload, JMeterTreeNode samplerNode)
            throws IOException {
        if (payload == null) {
            return null;
        }
        ensureEngineStartedSync();
        sampleLabelsById.put(payload.sampleId, payload.label);
        SampleAnalysisResponse resp = engineClient.processSample(payload);
        if (resp.kept) {
            keptCount++;
        } else {
            filteredCount++;
        }

        ApplyOutcome outcome =
                mutator.applyAnalysis(
                        treeModel,
                        resp,
                        coordinator.getPairedNodesSnapshot(),
                        mutationHistory,
                        liveSessionState,
                        filterConfig);
        if (outcome.removedFilteredNode) {
            appendLog(
                    String.format(
                            "  [filtered] Removed noise sample [%s] (%s)",
                            payload.label,
                            resp.filterRule));
        }
        if (outcome.assignedSamplerName != null && !outcome.assignedSamplerName.isEmpty()) {
            sampleLabelsById.put(payload.sampleId, outcome.assignedSamplerName);
        }
        for (String note : outcome.notes) {
            appendLog("Note: " + note);
        }
        if (outcome.writtenUsersCsvFile != null) {
            appendLog("Updated users CSV: " + outcome.writtenUsersCsvFile.getAbsolutePath());
        }
        if (resp.kept) {
            for (ExtractorSpec ext : resp.addExtractors) {
                appendLog(
                        String.format(
                                "+ %s (%s) on [%s] -> ${%s}",
                                ext.extractorName,
                                ext.extractorType,
                                sampleLabelsById.getOrDefault(
                                        ext.sourceSampleId, ext.sourceSampleId),
                                ext.varName));
            }
            for (ReplacementSpec rep : resp.replacements) {
                String kindTag = rep.isParameter ? "[param]" : (rep.isClientFunction ? "[fn]" : "[dynamic]");
                appendLog(
                        String.format(
                                "  %s -> %s %s in %s.%s on [%s] with %s",
                                kindTag,
                                rep.isParameter ? "parameterized" : "replaced",
                                shorten(rep.literalValue, 22),
                                rep.location,
                                rep.fieldName,
                                sampleLabelsById.getOrDefault(
                                        rep.targetSampleId, rep.targetSampleId),
                                rep.replacement));
            }
        }

        if (resp.warnings != null) {
            for (String w : resp.warnings) {
                appendLog("WARN: " + w);
            }
        }

        for (CorrelationSummary corr : resp.correlations) {
            correlationsById.put(corr.id, corr);
            notifyCorrelationUpdated(corr);
        }
        if (resp.parameters != null) {
            for (ParameterSpec p : resp.parameters) {
                parametersById.put(p.id, p);
            }
        }
        notifyStateChanged();
        return resp;
    }

    public int revertCorrelation(String correlationId) {
        JMeterTreeModel model = this.activeTreeModel;
        if (model == null && GuiPackage.getInstance() != null) {
            model = GuiPackage.getInstance().getTreeModel();
        }
        int count = mutator.revertCorrelation(model, correlationId, mutationHistory);
        CorrelationSummary removed = correlationsById.remove(correlationId);
        if (removed != null) {
            if (removed.varName != null) {
                liveSessionState.correlatedVarValues.remove(removed.varName);
            }
            if (engineClient.isRunning()) {
                try {
                    engineClient.revertCorrelation(correlationId);
                } catch (IOException ex) {
                    appendLog("Warning syncing reverted correlation to Python: " + ex.getMessage());
                }
            }
            appendLog(
                    "Reverted correlation ${"
                            + removed.varName
                            + "} ("
                            + count
                            + " change(s) undone)");
        }
        notifyStateChanged();
        return count;
    }

    public Map<String, String> exportReports(File outDir) throws IOException {
        if (outDir == null) {
            throw new IllegalArgumentException("Output directory is required.");
        }
        WorkerResponse resp = engineClient.exportReports(outDir);
        appendLog("Exported reports to " + outDir.getAbsolutePath());
        return resp.paths;
    }

    public void clearSessionData() {
        coordinator.reset();
        liveSessionState.reset();
        mutationHistory.clear();
        correlationsById.clear();
        parametersById.clear();
        sampleLabelsById.clear();
        logBuffer.clear();
        keptCount = 0;
        filteredCount = 0;
        notifyStateChanged();
    }

    /**
     * Ensures a runnable JMeter Test Plan recording topology exists in {@code treeModel}:
     * {@code TestPlan -> ThreadGroup, CookieManager, CacheManager, RecordingController, ProxyControl},
     * with {@link CorrAIRecorderListener} attached under {@link ProxyControl}.
     */
    public RecordingPlanSetup ensureRecordingPlanSetup(JMeterTreeModel treeModel, int port)
            throws IllegalUserActionException {
        if (treeModel == null) {
            throw new IllegalArgumentException("JMeterTreeModel cannot be null.");
        }

        JMeterTreeNode testPlanNode = ensureTestPlanNode(treeModel);
        ensureCookieManager(treeModel, testPlanNode);
        ensureCacheManager(treeModel, testPlanNode);

        JMeterTreeNode threadGroupNode = ensureThreadGroup(treeModel, testPlanNode);
        List<JMeterTreeNode> existingProxies = treeModel.getNodesOfType(ProxyControl.class);
        JMeterTreeNode recControllerNode = findFirstRecordingController(treeModel);
        if (recControllerNode == null && existingProxies.isEmpty()) {
            recControllerNode = ensureRecordingController(treeModel, threadGroupNode);
        } else if (recControllerNode == null && !existingProxies.isEmpty()) {
            ProxyControl existingPc = (ProxyControl) existingProxies.get(0).getUserObject();
            if (existingPc.getTarget() == null) {
                recControllerNode = ensureRecordingController(treeModel, threadGroupNode);
            }
        }

        JMeterTreeNode proxyNode =
                ensureProxyControl(treeModel, testPlanNode, recControllerNode, port);
        ensureRecorderListenerChild(treeModel, proxyNode);

        return new RecordingPlanSetup(
                testPlanNode,
                threadGroupNode,
                recControllerNode != null
                        ? recControllerNode
                        : ((ProxyControl) proxyNode.getUserObject()).getTarget(),
                proxyNode,
                (ProxyControl) proxyNode.getUserObject());
    }

    public void attachListenerToExistingRecorders(JMeterTreeModel treeModel) {
        if (treeModel == null) {
            return;
        }
        LiveTreeMutator.runOnTreeThread(
                () -> {
                    for (JMeterTreeNode proxyNode : treeModel.getNodesOfType(ProxyControl.class)) {
                        ensureRecorderListenerChild(treeModel, proxyNode);
                    }
                });
    }

    private void ensureAnalysisExecutor() {
        if (analysisExecutor == null || analysisExecutor.isShutdown()) {
            analysisExecutor =
                    Executors.newSingleThreadExecutor(
                            r -> {
                                Thread t = new Thread(r, "CorrAI-LiveAnalysis");
                                t.setDaemon(true);
                                return t;
                            });
        }
    }

    private void enqueuePairedSample(LiveSamplePayload payload, JMeterTreeNode node) {
        ExecutorService exec = this.analysisExecutor;
        if (exec == null || exec.isShutdown()) {
            return;
        }
        JMeterTreeModel model = this.activeTreeModel;
        exec.submit(
                () -> {
                    try {
                        processPairedSampleSync(model, payload, node);
                    } catch (Exception ex) {
                        appendLog("Analysis error for " + payload.label + ": " + ex.getMessage());
                        notifyError("Live correlation error: " + ex.getMessage(), ex);
                    }
                });
    }

    private static JMeterTreeNode ensureTestPlanNode(JMeterTreeModel treeModel)
            throws IllegalUserActionException {
        List<JMeterTreeNode> plans = treeModel.getNodesOfType(TestPlan.class);
        if (!plans.isEmpty()) {
            return plans.get(0);
        }
        JMeterTreeNode root = (JMeterTreeNode) treeModel.getRoot();
        TestPlan plan = new TestPlan("Test Plan");
        plan.setProperty(TestElement.GUI_CLASS, "org.apache.jmeter.control.gui.TestPlanGui");
        plan.setProperty(TestElement.TEST_CLASS, TestPlan.class.getName());
        plan.setEnabled(true);
        return treeModel.addComponent(plan, root);
    }

    private static void ensureCookieManager(
            JMeterTreeModel treeModel, JMeterTreeNode testPlanNode)
            throws IllegalUserActionException {
        if (!treeModel.getNodesOfType(CookieManager.class).isEmpty()) {
            return;
        }
        CookieManager cm = new CookieManager();
        cm.setName("HTTP Cookie Manager");
        cm.setClearEachIteration(true);
        cm.setEnabled(true);
        cm.setProperty(
                TestElement.GUI_CLASS, "org.apache.jmeter.protocol.http.gui.CookiePanel");
        cm.setProperty(TestElement.TEST_CLASS, CookieManager.class.getName());
        treeModel.addComponent(cm, testPlanNode);
    }

    private static void ensureCacheManager(JMeterTreeModel treeModel, JMeterTreeNode testPlanNode)
            throws IllegalUserActionException {
        if (!treeModel.getNodesOfType(CacheManager.class).isEmpty()) {
            return;
        }
        CacheManager cache = new CacheManager();
        cache.setName("HTTP Cache Manager");
        cache.setClearEachIteration(true);
        cache.setEnabled(true);
        cache.setProperty(
                TestElement.GUI_CLASS, "org.apache.jmeter.protocol.http.gui.CacheManagerGui");
        cache.setProperty(TestElement.TEST_CLASS, CacheManager.class.getName());
        treeModel.addComponent(cache, testPlanNode);
    }

    private JMeterTreeNode ensureThreadGroup(
            JMeterTreeModel treeModel, JMeterTreeNode testPlanNode)
            throws IllegalUserActionException {
        List<JMeterTreeNode> groups = treeModel.getNodesOfType(ThreadGroup.class);
        if (!groups.isEmpty()) {
            return groups.get(0);
        }
        LoopController loop = new LoopController();
        loop.setLoops(1);
        loop.setContinueForever(false);
        loop.setEnabled(true);
        loop.setProperty(TestElement.GUI_CLASS, "org.apache.jmeter.control.gui.LoopControlPanel");
        loop.setProperty(TestElement.TEST_CLASS, LoopController.class.getName());

        ThreadGroup tg = new ThreadGroup();
        String defaultTg =
                (filterConfig != null
                                && filterConfig.scriptPrefix != null
                                && !filterConfig.scriptPrefix.trim().isEmpty())
                        ? filterConfig.scriptPrefix.trim()
                        : LiveTreeMutator.DEFAULT_SCRIPT_PREFIX;
        tg.setName(defaultTg);
        tg.setNumThreads(1);
        tg.setRampUp(1);
        tg.setSamplerController(loop);
        tg.setProperty(ThreadGroup.ON_SAMPLE_ERROR, ThreadGroup.ON_SAMPLE_ERROR_CONTINUE);
        tg.setEnabled(true);
        tg.setProperty(TestElement.GUI_CLASS, "org.apache.jmeter.threads.gui.ThreadGroupGui");
        tg.setProperty(TestElement.TEST_CLASS, ThreadGroup.class.getName());
        return treeModel.addComponent(tg, testPlanNode);
    }

    private static JMeterTreeNode findFirstRecordingController(JMeterTreeModel treeModel) {
        List<JMeterTreeNode> controllers = treeModel.getNodesOfType(RecordingController.class);
        return controllers.isEmpty() ? null : controllers.get(0);
    }

    private static JMeterTreeNode ensureRecordingController(
            JMeterTreeModel treeModel, JMeterTreeNode threadGroupNode)
            throws IllegalUserActionException {
        List<JMeterTreeNode> controllers = treeModel.getNodesOfType(RecordingController.class);
        if (!controllers.isEmpty()) {
            return controllers.get(0);
        }
        RecordingController rc = new RecordingController();
        rc.setName("Recording Controller");
        rc.setEnabled(true);
        rc.setProperty(
                TestElement.GUI_CLASS,
                "org.apache.jmeter.protocol.http.control.gui.RecordController");
        rc.setProperty(TestElement.TEST_CLASS, RecordingController.class.getName());
        return treeModel.addComponent(rc, threadGroupNode);
    }

    private static JMeterTreeNode ensureProxyControl(
            JMeterTreeModel treeModel,
            JMeterTreeNode testPlanNode,
            JMeterTreeNode recordingControllerNode,
            int port)
            throws IllegalUserActionException {
        List<JMeterTreeNode> proxies = treeModel.getNodesOfType(ProxyControl.class);
        JMeterTreeNode proxyNode;
        ProxyControl pc;
        if (!proxies.isEmpty()) {
            proxyNode = proxies.get(0);
            pc = (ProxyControl) proxyNode.getUserObject();
            if (!isProxyRunning(pc) && port > 0 && pc.getPort() <= 0) {
                pc.setPort(port);
            }
        } else {
            pc = new ProxyControl();
            pc.setName("HTTP(S) Test Script Recorder");
            pc.setEnabled(true);
            pc.setProperty(
                    TestElement.GUI_CLASS,
                    "org.apache.jmeter.protocol.http.proxy.gui.ProxyControlGui");
            pc.setProperty(TestElement.TEST_CLASS, ProxyControl.class.getName());
            pc.setGroupingMode(0);
            proxyNode = treeModel.addComponent(pc, testPlanNode);
            pc.setPort(port > 0 ? port : 8888);
            pc.setCaptureHttpHeaders(true);
            pc.setSamplerFollowRedirects(true);
            pc.setUseKeepAlive(true);
            pc.setTarget(recordingControllerNode);
        }
        return proxyNode;
    }

    private void inspectInsertedSubtree(JMeterTreeModel treeModel, JMeterTreeNode node) {
        if (node == null) {
            return;
        }
        Object userObj = node.getUserObject();
        if (userObj instanceof ProxyControl && autoEnabled) {
            SwingUtilities.invokeLater(() -> ensureRecorderListenerChild(treeModel, node));
        } else if (userObj instanceof HTTPSamplerBase && recordingActive) {
            coordinator.onSamplerNodeInserted(treeModel, node);
        }
        Enumeration<?> children = node.children();
        while (children.hasMoreElements()) {
            Object child = children.nextElement();
            if (child instanceof JMeterTreeNode) {
                inspectInsertedSubtree(treeModel, (JMeterTreeNode) child);
            }
        }
    }

    private void ensureRecorderListenerChild(JMeterTreeModel treeModel, JMeterTreeNode proxyNode) {
        if (treeModel == null || proxyNode == null) {
            return;
        }
        if (!attachingProxyNodes.add(proxyNode)) {
            return;
        }
        try {
            Enumeration<?> children = proxyNode.children();
            while (children.hasMoreElements()) {
                Object child = children.nextElement();
                if (child instanceof JMeterTreeNode
                        && ((JMeterTreeNode) child).getUserObject()
                                instanceof CorrAIRecorderListener) {
                    return;
                }
            }
            CorrAIRecorderListener listener = new CorrAIRecorderListener();
            listener.setName("CorrAI Real-Time Auto-Correlator");
            listener.setEnabled(true);
            listener.setProperty(
                    TestElement.GUI_CLASS, CorrAIRecorderListenerGui.class.getName());
            listener.setProperty(
                    TestElement.TEST_CLASS, CorrAIRecorderListener.class.getName());
            treeModel.addComponent(listener, proxyNode);
        } catch (IllegalUserActionException ex) {
            appendLog("Could not attach CorrAIRecorderListener: " + ex.getMessage());
        } finally {
            attachingProxyNodes.remove(proxyNode);
        }
    }

    private void appendLog(String msg) {
        LOG.info("[CorrAI] {}", msg);
        String ts = new SimpleDateFormat("HH:mm:ss").format(new Date());
        String line = "[" + ts + "] " + msg;
        synchronized (logBuffer) {
            if (logBuffer.size() >= 400) {
                logBuffer.remove(0);
            }
            logBuffer.add(line);
        }
        for (Listener l : listeners) {
            l.onLogMessage(line);
        }
    }

    private void notifyStateChanged() {
        for (Listener l : listeners) {
            l.onStateChanged();
        }
    }

    private void notifyCorrelationUpdated(CorrelationSummary corr) {
        for (Listener l : listeners) {
            l.onCorrelationUpdated(corr);
        }
    }

    private void notifyError(String message, Throwable error) {
        for (Listener l : listeners) {
            l.onError(message, error);
        }
    }

    private static String shorten(String s, int max) {
        if (s == null || s.length() <= max) {
            return s == null ? "" : s;
        }
        return s.substring(0, max - 3) + "...";
    }
}
