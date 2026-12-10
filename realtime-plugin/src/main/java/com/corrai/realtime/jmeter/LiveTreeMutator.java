package com.corrai.realtime.jmeter;

import com.corrai.realtime.jmeter.LiveModels.EndpointDefaultsSpec;
import com.corrai.realtime.jmeter.LiveModels.ExtractorSpec;
import com.corrai.realtime.jmeter.LiveModels.ParameterSpec;
import com.corrai.realtime.jmeter.LiveModels.RealtimeFilterConfig;
import com.corrai.realtime.jmeter.LiveModels.ReplacementSpec;
import com.corrai.realtime.jmeter.LiveModels.SampleAnalysisResponse;
import java.io.File;
import java.io.IOException;
import java.lang.reflect.InvocationTargetException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Enumeration;
import java.util.IdentityHashMap;
import java.util.Iterator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.regex.Pattern;
import javax.swing.SwingUtilities;
import javax.swing.tree.TreeNode;
import org.apache.jmeter.config.Argument;
import org.apache.jmeter.config.Arguments;
import org.apache.jmeter.config.CSVDataSet;
import org.apache.jmeter.config.ConfigTestElement;
import org.apache.jmeter.control.LoopController;
import org.apache.jmeter.control.TransactionController;
import org.apache.jmeter.extractor.BoundaryExtractor;
import org.apache.jmeter.extractor.HtmlExtractor;
import org.apache.jmeter.extractor.RegexExtractor;
import org.apache.jmeter.extractor.json.jsonpath.JSONPostProcessor;
import org.apache.jmeter.gui.GuiPackage;
import org.apache.jmeter.gui.tree.JMeterTreeModel;
import org.apache.jmeter.gui.tree.JMeterTreeNode;
import org.apache.jmeter.protocol.http.control.Header;
import org.apache.jmeter.protocol.http.control.HeaderManager;
import org.apache.jmeter.protocol.http.control.RecordingController;
import org.apache.jmeter.protocol.http.sampler.HTTPSamplerBase;
import org.apache.jmeter.protocol.http.util.HTTPArgument;
import org.apache.jmeter.services.FileServer;
import org.apache.jmeter.testelement.AbstractScopedTestElement;
import org.apache.jmeter.testelement.TestElement;
import org.apache.jmeter.testelement.TestPlan;
import org.apache.jmeter.testelement.property.JMeterProperty;
import org.apache.jmeter.testelement.property.TestElementProperty;
import org.apache.jmeter.threads.ThreadGroup;

/**
 * Applies incremental JMeter Test Plan mutations (creating extractors and replacing dynamic values)
 * and supports exact per-correlation revert.
 */
public final class LiveTreeMutator {

    public static final String DEFAULT_SCRIPT_PREFIX = "SCR01";
    public static final String DEFAULT_TX_PATTERN = "{tg}_T{nn}";
    public static final String DEFAULT_SAMPLER_PATTERN = "{tg}_T{nn}_R{seq}";

    private static final Pattern STATIC_ASSET_EXT_PATTERN =
            Pattern.compile(
                    ".*\\.(?:css|js|mjs|png|jpe?g|gif|svg|ico|cur|bmp|tiff?|woff2?|ttf|eot|otf|map|webp|avif|mp4|webm|mp3|wav|ogg|flv|swf|wasm|webmanifest|gz|br)$",
                    Pattern.CASE_INSENSITIVE);

    /**
     * Undo record for a single live extractor or replacement mutation.
     */
    public static final class MutationRecord {
        public final String correlationId;
        public final String kind; // EXTRACTOR | PATH | ARGUMENT | HEADER
        public final JMeterTreeNode extractorNode;
        public final JMeterTreeNode targetNode;
        public final HTTPSamplerBase sampler;
        public final Argument argument;
        public final Header header;
        public final String appliedReplacement;
        public final String replacedLiteral;

        private MutationRecord(
                String correlationId,
                String kind,
                JMeterTreeNode extractorNode,
                JMeterTreeNode targetNode,
                HTTPSamplerBase sampler,
                Argument argument,
                Header header,
                String appliedReplacement,
                String replacedLiteral) {
            this.correlationId = correlationId;
            this.kind = kind;
            this.extractorNode = extractorNode;
            this.targetNode = targetNode;
            this.sampler = sampler;
            this.argument = argument;
            this.header = header;
            this.appliedReplacement = appliedReplacement;
            this.replacedLiteral = replacedLiteral;
        }
    }

    /**
     * Per-recording mutable state tracking live Transaction / Sampler counters and environment setup.
     */
    public static final class LiveSessionState {
        public boolean envInitialized;
        public String effectiveTgPrefix = DEFAULT_SCRIPT_PREFIX;
        public int nextTxIndex = 1;
        public final Map<JMeterTreeNode, Integer> txIndexByContainer = new IdentityHashMap<>();
        public final Map<JMeterTreeNode, Integer> samplerSeqByContainer = new IdentityHashMap<>();
        public final Set<JMeterTreeNode> renamedTxNodes =
                Collections.newSetFromMap(new IdentityHashMap<>());
        public EndpointDefaultsSpec firstEndpointDefaults;
        public final List<ParameterSpec> latestParameters = new ArrayList<>();
        public final Map<String, String> stashedPlanUdvs = new LinkedHashMap<>();
        public final Map<String, String> correlatedVarValues = new LinkedHashMap<>();
        public String lastUsersCsvWritten = "";
        public File csvBaseDirOverride;

        public void reset() {
            envInitialized = false;
            effectiveTgPrefix = DEFAULT_SCRIPT_PREFIX;
            nextTxIndex = 1;
            txIndexByContainer.clear();
            samplerSeqByContainer.clear();
            renamedTxNodes.clear();
            firstEndpointDefaults = null;
            latestParameters.clear();
            stashedPlanUdvs.clear();
            correlatedVarValues.clear();
            lastUsersCsvWritten = "";
        }
    }

    /**
     * Summary counts returned by applying one {@link SampleAnalysisResponse}.
     */
    public static final class ApplyOutcome {
        public int extractorsAdded;
        public int replacementsApplied;
        public boolean removedFilteredNode;
        public String assignedSamplerName = "";
        public File writtenUsersCsvFile;
        public final List<String> notes = new ArrayList<>();
    }

    public ApplyOutcome applyAnalysis(
            JMeterTreeModel treeModel,
            SampleAnalysisResponse response,
            Map<String, JMeterTreeNode> samplerNodesById,
            List<MutationRecord> history) {
        return applyAnalysis(treeModel, response, samplerNodesById, history, null, null);
    }

    public ApplyOutcome applyAnalysis(
            JMeterTreeModel treeModel,
            SampleAnalysisResponse response,
            Map<String, JMeterTreeNode> samplerNodesById,
            List<MutationRecord> history,
            LiveSessionState sessionState,
            RealtimeFilterConfig filterConfig) {
        final ApplyOutcome outcome = new ApplyOutcome();
        if (treeModel == null || response == null) {
            return outcome;
        }

        runOnTreeThread(
                () -> {
                    List<JMeterTreeNode> touchedNodes = new ArrayList<>();
                    JMeterTreeNode currentSampleNode = samplerNodesById.get(response.sampleId);

                    if (!response.kept) {
                        if (filterConfig != null
                                && filterConfig.removeFilteredSamplers
                                && !"redirect_hop".equals(response.filterRule)
                                && !"jmeter_recorder_filter".equals(response.filterRule)
                                && currentSampleNode != null
                                && currentSampleNode.getParent() != null) {
                            treeModel.removeNodeFromParent(currentSampleNode);
                            outcome.removedFilteredNode = true;
                        }
                        return;
                    }

                    if (sessionState != null && filterConfig != null && currentSampleNode != null) {
                        applyLiveEnvNamingAndParams(
                                treeModel,
                                currentSampleNode,
                                response,
                                sessionState,
                                filterConfig,
                                outcome,
                                touchedNodes);
                    }

                    for (ExtractorSpec spec : response.addExtractors) {
                        if (sessionState != null
                                && spec.varName != null
                                && sessionState.correlatedVarValues.containsKey(spec.varName)) {
                            continue;
                        }
                        JMeterTreeNode sourceNode = samplerNodesById.get(spec.sourceSampleId);
                        if (sourceNode == null) {
                            outcome.notes.add(
                                    "Source sampler node not found for extractor " + spec.varName);
                            continue;
                        }
                        if (hasExistingExtractor(sourceNode, spec.varName, spec.extractorType)) {
                            continue;
                        }
                        TestElement extractor = buildExtractorElement(spec);
                        try {
                            JMeterTreeNode created = treeModel.addComponent(extractor, sourceNode);
                            if (created != null) {
                                if (sessionState != null && spec.varName != null) {
                                    sessionState.correlatedVarValues.put(
                                            spec.varName,
                                            findLiteralForVar(response.replacements, spec.varName));
                                }
                                outcome.extractorsAdded++;
                                touchedNodes.add(sourceNode);
                                history.add(
                                        new MutationRecord(
                                                spec.correlationId,
                                                "EXTRACTOR",
                                                created,
                                                sourceNode,
                                                null,
                                                null,
                                                null,
                                                "",
                                                ""));
                            }
                        } catch (org.apache.jmeter.exceptions.IllegalUserActionException ex) {
                            outcome.notes.add(
                                    "Could not add extractor "
                                            + spec.varName
                                            + ": "
                                            + ex.getMessage());
                        }
                    }

                    for (ReplacementSpec rep : response.replacements) {
                        JMeterTreeNode targetNode = samplerNodesById.get(rep.targetSampleId);
                        if (targetNode == null) {
                            outcome.notes.add(
                                    "Target sampler node not found for replacement "
                                            + rep.replacement);
                            continue;
                        }
                        if (applyReplacement(treeModel, targetNode, rep, history)) {
                            outcome.replacementsApplied++;
                            touchedNodes.add(targetNode);
                        }
                    }

                    GuiPackage gui = GuiPackage.getInstance();
                    if (gui != null && gui.getMainFrame() != null && !touchedNodes.isEmpty()) {
                        JMeterTreeNode selected = gui.getTreeListener().getCurrentNode();
                        if (selected != null && touchedNodes.contains(selected)) {
                            gui.updateCurrentGui();
                        }
                    }
                });
        return outcome;
    }

    /**
     * Temporarily removes CorrAI-managed TestPlan User Defined Variables while {@code ProxyControl}
     * is recording so JMeter's {@code ValueReplacer} cannot rewrite host/port/parameter literals in paths/params.
     */
    public void stashRecordingConflictingUdvs(JMeterTreeModel treeModel, LiveSessionState state) {
        if (treeModel == null || state == null) {
            return;
        }
        runOnTreeThread(
                () -> {
                    JMeterTreeNode testPlanNode = findFirstNodeOfType(treeModel, TestPlan.class);
                    if (testPlanNode == null || !(testPlanNode.getUserObject() instanceof TestPlan)) {
                        return;
                    }
                    TestPlan plan = (TestPlan) testPlanNode.getUserObject();
                    Arguments args = plan.getArguments();
                    if (args == null) {
                        return;
                    }
                    boolean changed = false;
                    for (int i = args.getArgumentCount() - 1; i >= 0; i--) {
                        Argument arg = args.getArgument(i);
                        if (arg == null || arg.getName() == null) {
                            continue;
                        }
                        String name = arg.getName().trim();
                        if (isCorrAiManagedPlanUdv(name)) {
                            state.stashedPlanUdvs.putIfAbsent(name, arg.getValue() == null ? "" : arg.getValue());
                            args.removeArgument(i);
                            changed = true;
                        }
                    }
                    if (changed) {
                        treeModel.nodeChanged(testPlanNode);
                    }
                });
    }

    /**
     * Finalizes Test Plan structure AFTER recording stops: removes any residual filtered static-asset
     * nodes, re-numbers samplers gaplessly, adds Test Plan UDVs, configures ThreadGroup thread/ramp/loop
     * variables ONLY on the ThreadGroup, and ensures HTTP Request Defaults.
     */
    public int finalizeSessionOnStop(
            JMeterTreeModel treeModel,
            LiveSessionState state,
            RealtimeFilterConfig cfg,
            List<JMeterTreeNode> recordedSamplerNodes) {
        if (treeModel == null) {
            return 0;
        }
        final int[] sweptCount = {0};
        runOnTreeThread(
                () -> {
                    JMeterTreeNode testPlanNode = findFirstNodeOfType(treeModel, TestPlan.class);
                    JMeterTreeNode tgNode = findFirstNodeOfType(treeModel, ThreadGroup.class);

                    if (cfg != null && cfg.removeFilteredSamplers && recordedSamplerNodes != null) {
                        for (JMeterTreeNode node : recordedSamplerNodes) {
                            if (node != null
                                    && node.getParent() != null
                                    && node.getUserObject() instanceof HTTPSamplerBase) {
                                HTTPSamplerBase sampler = (HTTPSamplerBase) node.getUserObject();
                                if (isLikelyStaticAssetPath(sampler.getPath())
                                        || isLikelyStaticAssetPath(sampler.getName())) {
                                    treeModel.removeNodeFromParent(node);
                                    sweptCount[0]++;
                                }
                            }
                        }
                    }

                    if (cfg != null && cfg.autoNaming && state != null && sweptCount[0] > 0) {
                        renumberSurvivingSamplersInContainers(treeModel, state, cfg, recordedSamplerNodes);
                    }

                    if (testPlanNode != null && testPlanNode.getUserObject() instanceof TestPlan) {
                        TestPlan plan = (TestPlan) testPlanNode.getUserObject();
                        boolean changedPlan = false;
                        if (state != null && !state.stashedPlanUdvs.isEmpty()) {
                            for (Map.Entry<String, String> entry : state.stashedPlanUdvs.entrySet()) {
                                changedPlan |= ensurePlanUdvIfMissing(plan, entry.getKey(), entry.getValue());
                            }
                            state.stashedPlanUdvs.clear();
                        }

                        if (cfg != null && cfg.autoParameterize) {
                            String rawPrefix =
                                    (cfg.scriptPrefix == null || cfg.scriptPrefix.trim().isEmpty())
                                            ? DEFAULT_SCRIPT_PREFIX
                                            : cfg.scriptPrefix.trim();
                            String tgVar =
                                    sanitizeIdentifier(
                                            state != null ? state.effectiveTgPrefix : rawPrefix,
                                            DEFAULT_SCRIPT_PREFIX);
                            changedPlan |= ensurePlanUdvIfMissing(plan, tgVar + "_thread", "1");
                            changedPlan |= ensurePlanUdvIfMissing(plan, tgVar + "_iteration", "1");
                            changedPlan |= ensurePlanUdvIfMissing(plan, "dp_rampup", "1");

                            EndpointDefaultsSpec ep =
                                    state != null ? state.firstEndpointDefaults : null;
                            if (ep != null && ep.host != null && !ep.host.isEmpty()) {
                                changedPlan |= ensurePlanUdvIfMissing(plan, "dp_protocol", ep.protocol);
                                changedPlan |= ensurePlanUdvIfMissing(plan, "dp_host", ep.host);
                                if (ep.port != null && !ep.port.isEmpty()) {
                                    changedPlan |= ensurePlanUdvIfMissing(plan, "dp_port", ep.port);
                                }
                                ensureHttpRequestDefaults(treeModel, testPlanNode, ep);
                            }

                            changedPlan |=
                                    ensurePlanUdvIfMissing(
                                            plan,
                                            "dp_filepath",
                                            "${__BeanShell(import org.apache.jmeter.services.FileServer; "
                                                    + "FileServer.getFileServer().getBaseDir();)}");

                            if ("udv".equalsIgnoreCase(cfg.paramMode) && state != null) {
                                for (ParameterSpec p : state.latestParameters) {
                                    changedPlan |= ensurePlanUdvIfMissing(plan, p.field, p.run1Value);
                                }
                            }

                            if (tgNode != null && tgNode.getUserObject() instanceof ThreadGroup) {
                                ThreadGroup tg = (ThreadGroup) tgNode.getUserObject();
                                boolean changedTg = false;
                                String curThreads = tg.getPropertyAsString(ThreadGroup.NUM_THREADS);
                                if ("1".equals(curThreads) || curThreads.isEmpty()) {
                                    tg.setProperty(
                                            ThreadGroup.NUM_THREADS, "${" + tgVar + "_thread}");
                                    changedTg = true;
                                }
                                String curRamp = tg.getPropertyAsString(ThreadGroup.RAMP_TIME);
                                if ("1".equals(curRamp) || curRamp.isEmpty()) {
                                    tg.setProperty(ThreadGroup.RAMP_TIME, "${dp_rampup}");
                                    changedTg = true;
                                }
                                if (tg.getSamplerController() instanceof LoopController) {
                                    LoopController mc = (LoopController) tg.getSamplerController();
                                    String curLoops = mc.getPropertyAsString(LoopController.LOOPS);
                                    if ("1".equals(curLoops) || curLoops.isEmpty()) {
                                        mc.setProperty(
                                                LoopController.LOOPS, "${" + tgVar + "_iteration}");
                                        changedTg = true;
                                    }
                                }
                                if (changedTg) {
                                    treeModel.nodeChanged(tgNode);
                                }
                            }

                            scrubThreadControlVarsOutsideThreadGroup(treeModel, tgVar);
                        }

                        if (changedPlan) {
                            treeModel.nodeChanged(testPlanNode);
                        }
                    }

                    GuiPackage gui = GuiPackage.getInstance();
                    if (gui != null && gui.getMainFrame() != null) {
                        gui.updateCurrentGui();
                    }
                });
        return sweptCount[0];
    }

    private static String findLiteralForVar(List<ReplacementSpec> replacements, String varName) {
        if (replacements == null || varName == null) {
            return "";
        }
        String needle = "${" + varName + "}";
        for (ReplacementSpec rep : replacements) {
            if (needle.equals(rep.replacement) && rep.literalValue != null) {
                return rep.literalValue;
            }
        }
        return "";
    }

    /**
     * Belt-and-suspenders guard: ensures thread/rampup/iteration placeholders never appear
     * anywhere in HTTP Samplers or Headers (they belong ONLY inside ThreadGroup).
     */
    private static void scrubThreadControlVarsOutsideThreadGroup(
            JMeterTreeModel treeModel, String tgVar) {
        if (treeModel == null) {
            return;
        }
        String[] badRefs = {
            "${" + tgVar + "_thread}",
            "${" + tgVar + "_iteration}",
            "${dp_rampup}",
            "${SCR01_thread}",
            "${SCR01_iteration}",
            "${SER01_thread}",
            "${SER01_iteration}"
        };
        for (JMeterTreeNode node : treeModel.getNodesOfType(HTTPSamplerBase.class)) {
            if (!(node.getUserObject() instanceof HTTPSamplerBase)) {
                continue;
            }
            HTTPSamplerBase sampler = (HTTPSamplerBase) node.getUserObject();
            boolean changed = false;
            String path = sampler.getPath();
            if (path != null) {
                String cleaned = replaceAllNeedles(path, badRefs, "1");
                if (!cleaned.equals(path)) {
                    sampler.setPath(cleaned);
                    changed = true;
                }
            }
            Arguments args = sampler.getArguments();
            if (args != null) {
                for (int i = 0; i < args.getArgumentCount(); i++) {
                    Argument arg = args.getArgument(i);
                    if (arg != null && arg.getValue() != null) {
                        String val = arg.getValue();
                        String cleaned = replaceAllNeedles(val, badRefs, "1");
                        if (!cleaned.equals(val)) {
                            arg.setValue(cleaned);
                            changed = true;
                        }
                    }
                }
            }
            if (changed) {
                treeModel.nodeChanged(node);
            }
        }
        for (JMeterTreeNode hNode : treeModel.getNodesOfType(HeaderManager.class)) {
            if (!(hNode.getUserObject() instanceof HeaderManager)) {
                continue;
            }
            HeaderManager hm = (HeaderManager) hNode.getUserObject();
            boolean changed = false;
            for (int i = 0; i < hm.size(); i++) {
                Header hdr = hm.get(i);
                if (hdr != null && hdr.getValue() != null) {
                    String val = hdr.getValue();
                    String cleaned = replaceAllNeedles(val, badRefs, "1");
                    if (!cleaned.equals(val)) {
                        hdr.setValue(cleaned);
                        changed = true;
                    }
                }
            }
            if (changed) {
                treeModel.nodeChanged(hNode);
            }
        }
    }

    private static final Pattern JSON_TOKEN_PATTERN =
            Pattern.compile("\"(?:\\\\.|[^\"\\\\])*\"(?:\\s*:)?");

    private static String replaceTokenSafely(String source, String needle, String replacement) {
        if (source.equals(needle)) {
            return replacement;
        }
        if (needle.length() < 8 && needle.matches("^[A-Za-z0-9_]+$")) {
            return Pattern.compile("(?<![A-Za-z0-9_])" + Pattern.quote(needle) + "(?![A-Za-z0-9_])")
                    .matcher(source)
                    .replaceAll(java.util.regex.Matcher.quoteReplacement(replacement));
        }
        return source.replace(needle, replacement);
    }

    private static String replaceInJsonGap(String gap, List<String> needles, String replacement) {
        if (gap == null || gap.isEmpty()) {
            return gap;
        }
        String out = gap;
        for (String needle : needles) {
            if (needle != null && !needle.isEmpty() && out.contains(needle)) {
                out = Pattern.compile(
                                "(?<![A-Za-z0-9_.])"
                                        + Pattern.quote(needle)
                                        + "(?=\\s*(?:[,\\]\\}]|$))")
                        .matcher(out)
                        .replaceAll(java.util.regex.Matcher.quoteReplacement(replacement));
            }
        }
        return out;
    }

    private static String unescapeJsonStringToken(String quotedToken) {
        if (quotedToken == null || quotedToken.length() < 2) {
            return quotedToken == null ? "" : quotedToken;
        }
        String inner = quotedToken.substring(1, quotedToken.length() - 1);
        StringBuilder sb = new StringBuilder(inner.length());
        for (int i = 0; i < inner.length(); i++) {
            char ch = inner.charAt(i);
            if (ch == '\\' && i + 1 < inner.length()) {
                char next = inner.charAt(++i);
                switch (next) {
                    case '"':
                        sb.append('"');
                        break;
                    case '\\':
                        sb.append('\\');
                        break;
                    case '/':
                        sb.append('/');
                        break;
                    case 'n':
                        sb.append('\n');
                        break;
                    case 'r':
                        sb.append('\r');
                        break;
                    case 't':
                        sb.append('\t');
                        break;
                    case 'b':
                        sb.append('\b');
                        break;
                    case 'f':
                        sb.append('\f');
                        break;
                    default:
                        sb.append(next);
                        break;
                }
            } else {
                sb.append(ch);
            }
        }
        return sb.toString();
    }

    private static String quoteJsonString(String value) {
        StringBuilder sb = new StringBuilder(value.length() + 2);
        sb.append('"');
        for (int i = 0; i < value.length(); i++) {
            char ch = value.charAt(i);
            if (ch == '"') {
                sb.append("\\\"");
            } else if (ch == '\\') {
                sb.append("\\\\");
            } else if (ch == '\n') {
                sb.append("\\n");
            } else if (ch == '\r') {
                sb.append("\\r");
            } else if (ch == '\t') {
                sb.append("\\t");
            } else {
                sb.append(ch);
            }
        }
        sb.append('"');
        return sb.toString();
    }

    private static String replaceInJsonBody(
            String jsonText, List<String> needles, String replacement) {
        if (jsonText == null || jsonText.isEmpty()) {
            return jsonText;
        }
        java.util.regex.Matcher m = JSON_TOKEN_PATTERN.matcher(jsonText);
        StringBuilder out = new StringBuilder(jsonText.length());
        int last = 0;
        while (m.find()) {
            out.append(replaceInJsonGap(jsonText.substring(last, m.start()), needles, replacement));
            String token = m.group();
            if (token.trim().endsWith(":")) {
                // Never modify JSON object keys
                out.append(token);
            } else {
                String decoded = unescapeJsonStringToken(token);
                boolean matchedExact = false;
                for (String needle : needles) {
                    if (decoded.equals(needle)) {
                        out.append(quoteJsonString(replacement));
                        matchedExact = true;
                        break;
                    }
                }
                if (!matchedExact) {
                    String updated = decoded;
                    String trimmedDec = decoded.trim();
                    if (trimmedDec.startsWith("{") || trimmedDec.startsWith("[")) {
                        String nested = replaceInJsonBody(decoded, needles, replacement);
                        if (!nested.equals(decoded)) {
                            updated = nested;
                        }
                    } else if (decoded.length() >= 8) {
                        for (String needle : needles) {
                            if (needle == null || needle.length() < 4 || !updated.contains(needle)) {
                                continue;
                            }
                            if (updated.contains("Bearer " + needle)
                                    || updated.contains("?" + needle)
                                    || updated.contains("=" + needle)) {
                                updated = updated.replace(needle, replacement);
                            }
                        }
                    }
                    out.append(updated.equals(decoded) ? token : quoteJsonString(updated));
                }
            }
            last = m.end();
        }
        out.append(replaceInJsonGap(jsonText.substring(last), needles, replacement));
        return out.toString();
    }

    private static String replaceAllNeedles(String src, String[] needles, String rep) {
        String out = src;
        for (String n : needles) {
            if (n != null && !n.isEmpty() && out.contains(n)) {
                out = out.replace(n, rep);
            }
        }
        return out;
    }

    private static boolean isCorrAiManagedPlanUdv(String name) {
        if (name == null || name.isEmpty()) {
            return false;
        }
        return name.endsWith("_thread")
                || name.endsWith("_iteration")
                || "dp_rampup".equals(name)
                || name.startsWith("dp_");
    }

    public static boolean isLikelyStaticAssetPath(String rawPathOrUrl) {
        if (rawPathOrUrl == null || rawPathOrUrl.trim().isEmpty()) {
            return false;
        }
        String clean = rawPathOrUrl.trim();
        int schemeIdx = clean.indexOf("://");
        if (schemeIdx >= 0) {
            int slashIdx = clean.indexOf('/', schemeIdx + 3);
            clean = slashIdx >= 0 ? clean.substring(slashIdx) : "";
        }
        int qIdx = clean.indexOf('?');
        if (qIdx >= 0) {
            clean = clean.substring(0, qIdx);
        }
        int hashIdx = clean.indexOf('#');
        if (hashIdx >= 0) {
            clean = clean.substring(0, hashIdx);
        }
        int semiIdx = clean.indexOf(';');
        if (semiIdx >= 0) {
            clean = clean.substring(0, semiIdx);
        }
        clean = clean.trim();
        if (clean.isEmpty() || "/".equals(clean)) {
            return false;
        }
        return STATIC_ASSET_EXT_PATTERN.matcher(clean).matches();
    }

    private static void renumberSurvivingSamplersInContainers(
            JMeterTreeModel treeModel,
            LiveSessionState state,
            RealtimeFilterConfig cfg,
            List<JMeterTreeNode> recordedSamplerNodes) {
        if (recordedSamplerNodes == null || recordedSamplerNodes.isEmpty()) {
            return;
        }
        JMeterTreeNode tgNode = findFirstNodeOfType(treeModel, ThreadGroup.class);
        Map<JMeterTreeNode, Integer> seqPerContainer = new IdentityHashMap<>();
        String sPattern =
                (cfg.samplerPattern == null || cfg.samplerPattern.trim().isEmpty())
                        ? DEFAULT_SAMPLER_PATTERN
                        : cfg.samplerPattern;
        for (JMeterTreeNode samplerNode : recordedSamplerNodes) {
            if (samplerNode == null
                    || samplerNode.getParent() == null
                    || !(samplerNode.getUserObject() instanceof HTTPSamplerBase)) {
                continue;
            }
            JMeterTreeNode containerNode = findNamingContainer(samplerNode, tgNode);
            Integer txIdx = state.txIndexByContainer.get(containerNode);
            if (txIdx == null) {
                continue;
            }
            int seq = seqPerContainer.merge(containerNode, 1, Integer::sum);
            HTTPSamplerBase sampler = (HTTPSamplerBase) samplerNode.getUserObject();
            String updatedName =
                    formatNamingPattern(
                            sPattern,
                            state.effectiveTgPrefix,
                            txIdx,
                            seq,
                            "Step",
                            "req",
                            sampler.getMethod());
            if (!updatedName.equals(sampler.getName()) && !sPattern.contains("{path}")) {
                sampler.setName(updatedName);
                treeModel.nodeChanged(samplerNode);
            }
        }
    }

    private static void applyLiveEnvNamingAndParams(
            JMeterTreeModel treeModel,
            JMeterTreeNode samplerNode,
            SampleAnalysisResponse response,
            LiveSessionState state,
            RealtimeFilterConfig cfg,
            ApplyOutcome outcome,
            List<JMeterTreeNode> touchedNodes) {
        JMeterTreeNode testPlanNode = findFirstNodeOfType(treeModel, TestPlan.class);
        JMeterTreeNode tgNode = findAncestorNodeOfType(samplerNode, ThreadGroup.class);
        if (tgNode == null) {
            tgNode = findFirstNodeOfType(treeModel, ThreadGroup.class);
        }

        if (!state.envInitialized) {
            String configuredPrefix =
                    (cfg.scriptPrefix == null || cfg.scriptPrefix.trim().isEmpty())
                            ? DEFAULT_SCRIPT_PREFIX
                            : cfg.scriptPrefix.trim();
            if (cfg.autoNaming && tgNode != null && tgNode.getUserObject() instanceof ThreadGroup) {
                ThreadGroup tg = (ThreadGroup) tgNode.getUserObject();
                String curName = tg.getName() == null ? "" : tg.getName().trim();
                if (curName.isEmpty()
                        || "Thread Group".equalsIgnoreCase(curName)
                        || "SER01".equalsIgnoreCase(curName)
                        || "SCR01_Recorded".equalsIgnoreCase(curName)) {
                    state.effectiveTgPrefix = configuredPrefix;
                    tg.setName(configuredPrefix);
                    treeModel.nodeChanged(tgNode);
                    touchedNodes.add(tgNode);
                } else {
                    state.effectiveTgPrefix = sanitizeIdentifier(curName, configuredPrefix);
                }
            } else {
                state.effectiveTgPrefix = configuredPrefix;
            }
            state.envInitialized = true;
        }

        if (state.firstEndpointDefaults == null
                && response.endpointDefaults != null
                && response.endpointDefaults.host != null
                && !response.endpointDefaults.host.isEmpty()) {
            state.firstEndpointDefaults = response.endpointDefaults;
        }

        // Clear hardcoded host/port/protocol on recorded samplers matching HTTP Request Defaults
        // (HTTP Request Defaults + Test Plan UDVs are created on Stop so ValueReplacer never corrupts live recording)
        if (cfg.autoParameterize
                && response.endpointDefaults != null
                && response.endpointDefaults.matchesDefault
                && samplerNode.getUserObject() instanceof HTTPSamplerBase) {
            HTTPSamplerBase sampler = (HTTPSamplerBase) samplerNode.getUserObject();
            sampler.setDomain("");
            sampler.setProtocol("");
            sampler.setProperty("HTTPSampler.port", "");
            treeModel.nodeChanged(samplerNode);
            touchedNodes.add(samplerNode);
        }

        // Live Transaction + Sampler naming convention (SCR01 / SCR01_T01 / SCR01_T01_R01)
        if (cfg.autoNaming && samplerNode.getUserObject() instanceof HTTPSamplerBase) {
            HTTPSamplerBase sampler = (HTTPSamplerBase) samplerNode.getUserObject();
            JMeterTreeNode containerNode = findNamingContainer(samplerNode, tgNode);
            int txIdx = state.txIndexByContainer.computeIfAbsent(containerNode, k -> state.nextTxIndex++);
            String txAction =
                    (response.samplerAction == null || response.samplerAction.isEmpty())
                            ? "Step"
                            : response.samplerAction;

            if (containerNode != null && containerNode.getUserObject() instanceof TransactionController) {
                TransactionController tc = (TransactionController) containerNode.getUserObject();
                String existingTcName = tc.getName() == null ? "" : tc.getName().trim();
                String actionForTx = deriveTransactionAction(existingTcName, txAction);
                txAction = actionForTx;
                if (!state.renamedTxNodes.contains(containerNode)) {
                    state.renamedTxNodes.add(containerNode);
                    if (!matchesExplicitTxNaming(existingTcName, state.effectiveTgPrefix)) {
                        String txPattern =
                                (cfg.transactionPattern == null
                                                || cfg.transactionPattern.trim().isEmpty())
                                        ? DEFAULT_TX_PATTERN
                                        : cfg.transactionPattern;
                        String newTxName =
                                formatNamingPattern(
                                        txPattern,
                                        state.effectiveTgPrefix,
                                        txIdx,
                                        0,
                                        actionForTx,
                                        response.samplerPathSlug,
                                        sampler.getMethod());
                        tc.setName(newTxName);
                        treeModel.nodeChanged(containerNode);
                        touchedNodes.add(containerNode);
                    }
                }
            }

            int seq = state.samplerSeqByContainer.merge(containerNode, 1, Integer::sum);
            String sPattern =
                    (cfg.samplerPattern == null || cfg.samplerPattern.trim().isEmpty())
                            ? DEFAULT_SAMPLER_PATTERN
                            : cfg.samplerPattern;
            String newSamplerName =
                    formatNamingPattern(
                            sPattern,
                            state.effectiveTgPrefix,
                            txIdx,
                            seq,
                            txAction,
                            response.samplerPathSlug,
                            sampler.getMethod());
            sampler.setName(newSamplerName);
            outcome.assignedSamplerName = newSamplerName;
            treeModel.nodeChanged(samplerNode);
            touchedNodes.add(samplerNode);
        }

        // Track user-input parameters; CSVDataSet + users.csv update live, UDVs wait until Stop
        if (cfg.autoParameterize && response.parameters != null && !response.parameters.isEmpty()) {
            state.latestParameters.clear();
            state.latestParameters.addAll(response.parameters);
            if (!"udv".equalsIgnoreCase(cfg.paramMode)
                    && testPlanNode != null
                    && testPlanNode.getUserObject() instanceof TestPlan) {
                String relCsv =
                        (cfg.csvFilename == null || cfg.csvFilename.trim().isEmpty())
                                ? "data/users.csv"
                                : cfg.csvFilename.trim().replace('\\', '/');
                ensureCsvDataSet(treeModel, testPlanNode, response.parameters, relCsv);
                if (response.usersCsv != null
                        && !response.usersCsv.isEmpty()
                        && !response.usersCsv.equals(state.lastUsersCsvWritten)) {
                    File csvFile = writeLiveUsersCsv(state, relCsv, response.usersCsv, outcome);
                    if (csvFile != null) {
                        state.lastUsersCsvWritten = response.usersCsv;
                        outcome.writtenUsersCsvFile = csvFile;
                    }
                }
            }
        }
    }

    private static boolean ensurePlanUdvIfMissing(TestPlan plan, String name, String value) {
        if (plan == null || name == null || name.isEmpty() || value == null) {
            return false;
        }
        Map<String, String> existing = plan.getUserDefinedVariables();
        if (existing != null && existing.containsKey(name)) {
            return false;
        }
        plan.addParameter(name, value);
        return true;
    }

    private static void ensureHttpRequestDefaults(
            JMeterTreeModel treeModel, JMeterTreeNode testPlanNode, EndpointDefaultsSpec ep) {
        for (JMeterTreeNode node : treeModel.getNodesOfType(ConfigTestElement.class)) {
            Object uo = node.getUserObject();
            if (uo instanceof ConfigTestElement
                    && "HTTP Request Defaults".equals(((ConfigTestElement) uo).getName())) {
                return;
            }
        }
        ConfigTestElement cfg = new ConfigTestElement();
        cfg.setName("HTTP Request Defaults");
        cfg.setEnabled(true);
        cfg.setProperty(
                TestElement.GUI_CLASS, "org.apache.jmeter.protocol.http.config.gui.HttpDefaultsGui");
        cfg.setProperty(TestElement.TEST_CLASS, ConfigTestElement.class.getName());
        cfg.setProperty(new TestElementProperty("HTTPsampler.Arguments", new Arguments()));
        cfg.setProperty("HTTPSampler.domain", "${dp_host}");
        cfg.setProperty(
                "HTTPSampler.port",
                (ep.port != null && !ep.port.isEmpty()) ? "${dp_port}" : "");
        cfg.setProperty(
                "HTTPSampler.protocol",
                (ep.protocol != null && !ep.protocol.isEmpty()) ? "${dp_protocol}" : "");
        cfg.setProperty("HTTPSampler.contentEncoding", "UTF-8");
        cfg.setProperty("HTTPSampler.path", "");
        cfg.setProperty("HTTPSampler.concurrentPool", "6");
        try {
            treeModel.addComponent(cfg, testPlanNode);
        } catch (org.apache.jmeter.exceptions.IllegalUserActionException ignored) {
            // Ignore
        }
    }

    private static void ensureCsvDataSet(
            JMeterTreeModel treeModel,
            JMeterTreeNode testPlanNode,
            List<ParameterSpec> parameters,
            String relCsvPath) {
        List<String> fields = new ArrayList<>();
        for (ParameterSpec p : parameters) {
            if (p.field != null && !p.field.isEmpty()) {
                fields.add(p.field);
            }
        }
        if (fields.isEmpty()) {
            return;
        }
        String varNames = String.join(",", fields);
        String resolvedFilename = resolveCsvFilenameExpr(relCsvPath);

        List<JMeterTreeNode> existing = treeModel.getNodesOfType(CSVDataSet.class);
        if (!existing.isEmpty() && existing.get(0).getUserObject() instanceof CSVDataSet) {
            JMeterTreeNode node = existing.get(0);
            CSVDataSet csv = (CSVDataSet) node.getUserObject();
            csv.setVariableNames(varNames);
            csv.setProperty("variableNames", varNames);
            csv.setFilename(resolvedFilename);
            csv.setProperty("filename", resolvedFilename);
            treeModel.nodeChanged(node);
            return;
        }

        CSVDataSet csv = new CSVDataSet();
        String stem = deriveCsvStem(relCsvPath);
        csv.setName("CSV_" + stem);
        csv.setEnabled(true);
        csv.setProperty(TestElement.GUI_CLASS, "org.apache.jmeter.testbeans.gui.TestBeanGUI");
        csv.setProperty(TestElement.TEST_CLASS, CSVDataSet.class.getName());
        csv.setDelimiter(",");
        csv.setProperty("delimiter", ",");
        csv.setFileEncoding("UTF-8");
        csv.setProperty("fileEncoding", "UTF-8");
        csv.setFilename(resolvedFilename);
        csv.setProperty("filename", resolvedFilename);
        csv.setIgnoreFirstLine(true);
        csv.setProperty("ignoreFirstLine", true);
        csv.setQuotedData(false);
        csv.setProperty("quotedData", false);
        csv.setRecycle(true);
        csv.setProperty("recycle", true);
        csv.setShareMode("shareMode.all");
        csv.setProperty("shareMode", "shareMode.all");
        csv.setStopThread(false);
        csv.setProperty("stopThread", false);
        csv.setVariableNames(varNames);
        csv.setProperty("variableNames", varNames);
        try {
            treeModel.addComponent(csv, testPlanNode);
        } catch (org.apache.jmeter.exceptions.IllegalUserActionException ignored) {
            // Ignore
        }
    }

    private static File writeLiveUsersCsv(
            LiveSessionState state, String relCsvPath, String csvContent, ApplyOutcome outcome) {
        try {
            File baseDir = state.csvBaseDirOverride;
            if (baseDir == null) {
                String fsBase = FileServer.getFileServer().getBaseDir();
                baseDir =
                        (fsBase != null && !fsBase.trim().isEmpty())
                                ? new File(fsBase.trim())
                                : new File(".");
            }
            String cleanRel = relCsvPath.startsWith("./") ? relCsvPath.substring(2) : relCsvPath;
            File outFile =
                    new File(cleanRel).isAbsolute()
                            ? new File(cleanRel)
                            : new File(baseDir, cleanRel.replace('/', File.separatorChar));
            File parent = outFile.getParentFile();
            if (parent != null) {
                parent.mkdirs();
            }
            Files.write(outFile.toPath(), csvContent.getBytes(StandardCharsets.UTF_8));
            return outFile;
        } catch (IOException ex) {
            outcome.notes.add("Could not write users.csv: " + ex.getMessage());
            return null;
        }
    }

    private static String resolveCsvFilenameExpr(String relCsvPath) {
        String clean = relCsvPath.trim().replace('\\', '/');
        if (clean.startsWith("${") || clean.startsWith("/") || clean.matches("^[A-Za-z]:/.*")) {
            return clean;
        }
        if (clean.startsWith("./")) {
            clean = clean.substring(2);
        }
        while (clean.startsWith("/")) {
            clean = clean.substring(1);
        }
        if (clean.isEmpty()) {
            clean = "data/users.csv";
        }
        return "${dp_filepath}/" + clean;
    }

    private static String deriveCsvStem(String relCsvPath) {
        String norm = relCsvPath.replace('\\', '/');
        int slash = norm.lastIndexOf('/');
        String file = slash >= 0 ? norm.substring(slash + 1) : norm;
        int dot = file.indexOf('.');
        String stem = dot > 0 ? file.substring(0, dot) : file;
        return stem.isEmpty() ? "users" : stem;
    }

    private static JMeterTreeNode findFirstNodeOfType(JMeterTreeModel treeModel, Class<?> type) {
        List<JMeterTreeNode> nodes = treeModel.getNodesOfType(type);
        return nodes.isEmpty() ? null : nodes.get(0);
    }

    private static JMeterTreeNode findAncestorNodeOfType(JMeterTreeNode node, Class<?> type) {
        TreeNode cur = node != null ? node.getParent() : null;
        while (cur instanceof JMeterTreeNode) {
            JMeterTreeNode jNode = (JMeterTreeNode) cur;
            if (type.isInstance(jNode.getUserObject())) {
                return jNode;
            }
            cur = jNode.getParent();
        }
        return null;
    }

    private static JMeterTreeNode findNamingContainer(
            JMeterTreeNode samplerNode, JMeterTreeNode tgNode) {
        JMeterTreeNode tx = findAncestorNodeOfType(samplerNode, TransactionController.class);
        if (tx != null) {
            return tx;
        }
        JMeterTreeNode rec = findAncestorNodeOfType(samplerNode, RecordingController.class);
        if (rec != null) {
            return rec;
        }
        return tgNode != null ? tgNode : (JMeterTreeNode) samplerNode.getParent();
    }

    private static String deriveTransactionAction(String existingTcName, String fallbackAction) {
        if (existingTcName == null
                || existingTcName.isEmpty()
                || "Transaction Controller".equalsIgnoreCase(existingTcName)
                || "Recording Controller".equalsIgnoreCase(existingTcName)) {
            return fallbackAction;
        }
        String stripped = existingTcName.replaceFirst("^(?:[A-Za-z]+\\d+_?)?T\\d+_?", "");
        if (stripped.isEmpty()) {
            return fallbackAction;
        }
        StringBuilder sb = new StringBuilder();
        for (String tok : stripped.split("[-_.\\s]+")) {
            String clean = tok.replaceAll("[^a-zA-Z0-9]", "");
            if (!clean.isEmpty()) {
                sb.append(Character.toUpperCase(clean.charAt(0))).append(clean.substring(1));
            }
        }
        return sb.length() > 0 ? sb.toString() : fallbackAction;
    }

    private static boolean matchesExplicitTxNaming(String existingName, String tgPrefix) {
        if (existingName == null || existingName.isEmpty()) {
            return false;
        }
        String upper = existingName.toUpperCase(Locale.ROOT);
        String tgUpper = tgPrefix.toUpperCase(Locale.ROOT);
        return upper.matches("^" + java.util.regex.Pattern.quote(tgUpper) + "_?T\\d+.*");
    }

    private static String formatNamingPattern(
            String pattern,
            String tg,
            int txIdx,
            int seq,
            String action,
            String pathSlug,
            String method) {
        String nn = String.format(Locale.ROOT, "%02d", Math.max(1, txIdx));
        String sq = String.format(Locale.ROOT, "%02d", Math.max(1, seq));
        String slug = (pathSlug == null || pathSlug.isEmpty()) ? "req" : pathSlug;
        String act = (action == null || action.isEmpty()) ? "Step" : action;
        String meth = (method == null || method.isEmpty()) ? "GET" : method.toUpperCase(Locale.ROOT);
        return pattern
                .replace("{tg}", tg)
                .replace("{thread_group}", tg)
                .replace("{nn}", nn)
                .replace("{seq}", sq)
                .replace("{Action}", act)
                .replace("{action}", act)
                .replace("{path}", slug)
                .replace("{METHOD}", meth)
                .replace("{method}", meth);
    }

    private static String sanitizeIdentifier(String raw, String fallback) {
        if (raw == null) {
            return fallback;
        }
        String cleaned = raw.trim().replaceAll("[^a-zA-Z0-9_]+", "_").replaceAll("^_+|_+$", "");
        return cleaned.isEmpty() ? fallback : cleaned;
    }

    public int revertCorrelation(
            JMeterTreeModel treeModel, String correlationId, List<MutationRecord> history) {
        if (treeModel == null || correlationId == null || correlationId.isEmpty()) {
            return 0;
        }
        final int[] reverted = {0};
        runOnTreeThread(
                () -> {
                    for (int i = history.size() - 1; i >= 0; i--) {
                        MutationRecord rec = history.get(i);
                        if (!correlationId.equals(rec.correlationId)) {
                            continue;
                        }
                        if ("EXTRACTOR".equals(rec.kind) && rec.extractorNode != null) {
                            if (rec.extractorNode.getParent() != null) {
                                treeModel.removeNodeFromParent(rec.extractorNode);
                                reverted[0]++;
                            }
                        } else if ("PATH".equals(rec.kind) && rec.sampler != null) {
                            String cur = rec.sampler.getPath();
                            if (cur != null && cur.contains(rec.appliedReplacement)) {
                                rec.sampler.setPath(
                                        cur.replace(rec.appliedReplacement, rec.replacedLiteral));
                                treeModel.nodeChanged(rec.targetNode);
                                reverted[0]++;
                            }
                        } else if ("ARGUMENT".equals(rec.kind) && rec.argument != null) {
                            String cur = rec.argument.getValue();
                            if (cur != null && cur.contains(rec.appliedReplacement)) {
                                rec.argument.setValue(
                                        cur.replace(rec.appliedReplacement, rec.replacedLiteral));
                                treeModel.nodeChanged(rec.targetNode);
                                reverted[0]++;
                            }
                        } else if ("HEADER".equals(rec.kind) && rec.header != null) {
                            String cur = rec.header.getValue();
                            if (cur != null && cur.contains(rec.appliedReplacement)) {
                                rec.header.setValue(
                                        cur.replace(rec.appliedReplacement, rec.replacedLiteral));
                                treeModel.nodeChanged(rec.targetNode);
                                reverted[0]++;
                            }
                        }
                        history.remove(i);
                    }
                    GuiPackage gui = GuiPackage.getInstance();
                    if (gui != null && gui.getMainFrame() != null) {
                        gui.updateCurrentGui();
                    }
                });
        return reverted[0];
    }

    private static TestElement buildExtractorElement(ExtractorSpec spec) {
        String type = spec.extractorType == null ? "RegexExtractor" : spec.extractorType;
        String name =
                (spec.extractorName != null && !spec.extractorName.isEmpty())
                        ? spec.extractorName
                        : ("Extract_" + spec.varName);

        TestElement element;
        if ("JSONPostProcessor".equals(type)) {
            JSONPostProcessor json = new JSONPostProcessor();
            json.setProperty(
                    TestElement.GUI_CLASS,
                    "org.apache.jmeter.extractor.json.jsonpath.gui.JSONPostProcessorGui");
            json.setProperty(TestElement.TEST_CLASS, JSONPostProcessor.class.getName());
            json.setRefNames(spec.varName);
            json.setJsonPathExpressions(spec.expression);
            json.setMatchNumbers(String.valueOf(spec.matchNumber));
            json.setDefaultValues(spec.defaultValue == null ? "" : spec.defaultValue);
            element = json;
        } else if ("HtmlExtractor".equals(type)) {
            HtmlExtractor css = new HtmlExtractor();
            css.setProperty(
                    TestElement.GUI_CLASS, "org.apache.jmeter.extractor.gui.HtmlExtractorGui");
            css.setProperty(TestElement.TEST_CLASS, HtmlExtractor.class.getName());
            css.setExtractor(HtmlExtractor.EXTRACTOR_JSOUP);
            css.setExpression(spec.expression);
            css.setAttribute(spec.cssAttribute == null ? "" : spec.cssAttribute);
            css.setRefName(spec.varName);
            css.setMatchNumber(spec.matchNumber);
            css.setDefaultValue(spec.defaultValue == null ? "" : spec.defaultValue);
            element = css;
        } else if ("BoundaryExtractor".equals(type)) {
            BoundaryExtractor boundary = new BoundaryExtractor();
            boundary.setProperty(
                    TestElement.GUI_CLASS, "org.apache.jmeter.extractor.gui.BoundaryExtractorGui");
            boundary.setProperty(TestElement.TEST_CLASS, BoundaryExtractor.class.getName());
            boundary.setUseField(mapScopeTarget(spec.scopeTarget));
            boundary.setLeftBoundary(spec.leftBoundary == null ? "" : spec.leftBoundary);
            boundary.setRightBoundary(spec.rightBoundary == null ? "" : spec.rightBoundary);
            boundary.setRefName(spec.varName);
            boundary.setMatchNumber(spec.matchNumber);
            boundary.setDefaultValue(spec.defaultValue == null ? "" : spec.defaultValue);
            element = boundary;
        } else {
            RegexExtractor regex = new RegexExtractor();
            regex.setProperty(
                    TestElement.GUI_CLASS, "org.apache.jmeter.extractor.gui.RegexExtractorGui");
            regex.setProperty(TestElement.TEST_CLASS, RegexExtractor.class.getName());
            regex.setUseField(mapScopeTarget(spec.scopeTarget));
            regex.setRegex(spec.expression);
            regex.setTemplate("$1$");
            regex.setRefName(spec.varName);
            regex.setMatchNumber(spec.matchNumber);
            regex.setDefaultValue(spec.defaultValue == null ? "" : spec.defaultValue);
            element = regex;
        }

        if (element instanceof AbstractScopedTestElement) {
            AbstractScopedTestElement scoped = (AbstractScopedTestElement) element;
            if (spec.scopeAllSubsamples) {
                scoped.setScopeAll();
            } else {
                scoped.setScopeParent();
            }
        }

        element.setName(name);
        element.setEnabled(true);
        if (spec.comment != null && !spec.comment.isEmpty()) {
            element.setComment(spec.comment);
        }
        return element;
    }

    private static String mapScopeTarget(String scopeTarget) {
        if ("headers".equalsIgnoreCase(scopeTarget)) {
            return RegexExtractor.USE_HDRS;
        }
        if ("url".equalsIgnoreCase(scopeTarget)) {
            return RegexExtractor.USE_URL;
        }
        return RegexExtractor.USE_BODY;
    }

    private static boolean hasExistingExtractor(
            JMeterTreeNode sourceNode, String varName, String extractorType) {
        if (sourceNode == null || varName == null || varName.isEmpty()) {
            return false;
        }
        Enumeration<?> children = sourceNode.children();
        while (children.hasMoreElements()) {
            Object childObj = children.nextElement();
            if (!(childObj instanceof JMeterTreeNode)) {
                continue;
            }
            Object userObj = ((JMeterTreeNode) childObj).getUserObject();
            if (userObj instanceof JSONPostProcessor && "JSONPostProcessor".equals(extractorType)) {
                if (varName.equals(((JSONPostProcessor) userObj).getRefNames())) {
                    return true;
                }
            } else if (userObj instanceof HtmlExtractor && "HtmlExtractor".equals(extractorType)) {
                if (varName.equals(((HtmlExtractor) userObj).getRefName())) {
                    return true;
                }
            } else if (userObj instanceof BoundaryExtractor
                    && "BoundaryExtractor".equals(extractorType)) {
                if (varName.equals(((BoundaryExtractor) userObj).getRefName())) {
                    return true;
                }
            } else if (userObj instanceof RegexExtractor && "RegexExtractor".equals(extractorType)) {
                if (varName.equals(((RegexExtractor) userObj).getRefName())) {
                    return true;
                }
            }
        }
        return false;
    }

    private static boolean applyReplacement(
            JMeterTreeModel treeModel,
            JMeterTreeNode targetNode,
            ReplacementSpec rep,
            List<MutationRecord> history) {
        Object userObj = targetNode.getUserObject();
        if (!(userObj instanceof HTTPSamplerBase)) {
            return false;
        }
        HTTPSamplerBase sampler = (HTTPSamplerBase) userObj;
        List<String> needles = buildCandidateNeedles(rep);
        if (needles.isEmpty() || rep.replacement == null || rep.replacement.isEmpty()) {
            return false;
        }

        String loc = rep.location == null ? "" : rep.location.toLowerCase(Locale.ROOT);
        boolean changed = false;

        if ("path".equals(loc)) {
            changed |= replaceInSamplerPath(sampler, targetNode, rep, needles, history);
        } else if ("query".equals(loc)) {
            changed |= replaceInArguments(sampler, targetNode, rep, needles, true, history);
            if (!changed) {
                changed |= replaceInSamplerPath(sampler, targetNode, rep, needles, history);
            }
        } else if ("body_json".equals(loc) || "body_form".equals(loc) || "body_raw".equals(loc)) {
            changed |= replaceInArguments(sampler, targetNode, rep, needles, false, history);
        } else if ("header".equals(loc) || "cookie".equals(loc)) {
            changed |= replaceInHeaderManagers(targetNode, rep, needles, history);
        } else {
            // Defensive fallback across all sampler locations
            changed |= replaceInSamplerPath(sampler, targetNode, rep, needles, history);
            changed |= replaceInArguments(sampler, targetNode, rep, needles, false, history);
            changed |= replaceInHeaderManagers(targetNode, rep, needles, history);
        }

        if (changed) {
            treeModel.nodeChanged(targetNode);
        }
        return changed;
    }

    private static boolean replaceInSamplerPath(
            HTTPSamplerBase sampler,
            JMeterTreeNode targetNode,
            ReplacementSpec rep,
            List<String> needles,
            List<MutationRecord> history) {
        String path = sampler.getPath();
        if (path == null || path.isEmpty()) {
            return false;
        }
        boolean isQueryLoc = "query".equalsIgnoreCase(rep.location);
        for (String needle : needles) {
            if (needle.isEmpty() || !path.contains(needle) || needle.equals(rep.replacement)) {
                continue;
            }
            String updated = path;
            if (isQueryLoc && rep.fieldName != null && !rep.fieldName.isEmpty()) {
                String kvNeedle = rep.fieldName + "=" + needle;
                String kvRep = rep.fieldName + "=" + rep.replacement;
                if (updated.contains(kvNeedle)) {
                    updated = updated.replace(kvNeedle, kvRep);
                }
            }
            if (updated.equals(path)) {
                if (needle.matches("^[A-Za-z0-9_]+$")) {
                    updated =
                            Pattern.compile(
                                            "(?<![A-Za-z0-9_])"
                                                    + Pattern.quote(needle)
                                                    + "(?![A-Za-z0-9_])")
                                    .matcher(path)
                                    .replaceAll(
                                            java.util.regex.Matcher.quoteReplacement(
                                                    rep.replacement));
                } else {
                    updated = replaceTokenSafely(path, needle, rep.replacement);
                }
            }
            if (!updated.equals(path)) {
                sampler.setPath(updated);
                history.add(
                        new MutationRecord(
                                rep.correlationId,
                                "PATH",
                                null,
                                targetNode,
                                sampler,
                                null,
                                null,
                                rep.replacement,
                                needle));
                return true;
            }
        }
        return false;
    }

    private static boolean replaceInArguments(
            HTTPSamplerBase sampler,
            JMeterTreeNode targetNode,
            ReplacementSpec rep,
            List<String> needles,
            boolean preferNamedArg,
            List<MutationRecord> history) {
        Arguments args = sampler.getArguments();
        if (args == null) {
            return false;
        }

        List<Argument> orderedArgs = new ArrayList<>();
        Iterator<JMeterProperty> it = args.iterator();
        while (it.hasNext()) {
            Object val = it.next().getObjectValue();
            if (val instanceof Argument) {
                Argument arg = (Argument) val;
                if (preferNamedArg
                        && rep.fieldName != null
                        && !rep.fieldName.isEmpty()
                        && rep.fieldName.equalsIgnoreCase(arg.getName())) {
                    orderedArgs.add(0, arg);
                } else {
                    orderedArgs.add(arg);
                }
            }
        }

        boolean changed = false;
        boolean isJsonBodyLoc = "body_json".equalsIgnoreCase(rep.location);
        for (Argument arg : orderedArgs) {
            String current = arg.getValue();
            if (current == null || current.isEmpty()) {
                continue;
            }
            String trimmed = current.trim();
            boolean looksJson =
                    (isJsonBodyLoc || sampler.getPostBodyRaw())
                            && (trimmed.startsWith("{") || trimmed.startsWith("["));
            if (looksJson) {
                String updatedJson = replaceInJsonBody(current, needles, rep.replacement);
                if (!updatedJson.equals(current)) {
                    String matchedNeedle = needles.get(0);
                    for (String n : needles) {
                        if (n != null && !n.isEmpty() && current.contains(n)) {
                            matchedNeedle = n;
                            break;
                        }
                    }
                    arg.setValue(updatedJson);
                    history.add(
                            new MutationRecord(
                                    rep.correlationId,
                                    "ARGUMENT",
                                    null,
                                    targetNode,
                                    sampler,
                                    arg,
                                    null,
                                    rep.replacement,
                                    matchedNeedle));
                    changed = true;
                }
            } else {
                for (String needle : needles) {
                    if (!needle.isEmpty() && current.contains(needle)) {
                        String updated = replaceTokenSafely(current, needle, rep.replacement);
                        if (!updated.equals(current)) {
                            arg.setValue(updated);
                            history.add(
                                    new MutationRecord(
                                            rep.correlationId,
                                            "ARGUMENT",
                                            null,
                                            targetNode,
                                            sampler,
                                            arg,
                                            null,
                                            rep.replacement,
                                            needle));
                            changed = true;
                            break;
                        }
                    }
                }
            }
            if (changed && preferNamedArg) {
                break;
            }
        }
        return changed;
    }

    private static boolean replaceInHeaderManagers(
            JMeterTreeNode targetNode,
            ReplacementSpec rep,
            List<String> needles,
            List<MutationRecord> history) {
        boolean changed = false;
        boolean isCookie = "cookie".equalsIgnoreCase(rep.location);
        Enumeration<?> children = targetNode.children();
        while (children.hasMoreElements()) {
            Object childObj = children.nextElement();
            if (!(childObj instanceof JMeterTreeNode)) {
                continue;
            }
            JMeterTreeNode childNode = (JMeterTreeNode) childObj;
            Object userObj = childNode.getUserObject();
            if (!(userObj instanceof HeaderManager)) {
                continue;
            }
            HeaderManager hm = (HeaderManager) userObj;
            String expectedHeader = extractHeaderName(rep.fieldName, rep.fieldPath);
            for (int i = 0; i < hm.size(); i++) {
                Header hdr = hm.get(i);
                if (hdr == null) {
                    continue;
                }
                String hName = hdr.getName() == null ? "" : hdr.getName();
                if (isCookie) {
                    if (!"cookie".equalsIgnoreCase(hName)) {
                        continue;
                    }
                } else if (!expectedHeader.isEmpty()
                        && !expectedHeader.equalsIgnoreCase(hName)) {
                    continue;
                }
                String curVal = hdr.getValue();
                if (curVal == null || curVal.isEmpty()) {
                    continue;
                }
                for (String needle : needles) {
                    if (!needle.isEmpty() && curVal.contains(needle)) {
                        String updated = curVal.replace(needle, rep.replacement);
                        if (!updated.equals(curVal)) {
                            hdr.setValue(updated);
                            history.add(
                                    new MutationRecord(
                                            rep.correlationId,
                                            "HEADER",
                                            null,
                                            childNode,
                                            null,
                                            null,
                                            hdr,
                                            rep.replacement,
                                            needle));
                            changed = true;
                            break;
                        }
                    }
                }
            }
        }
        return changed;
    }

    private static String extractHeaderName(String fieldName, String fieldPath) {
        if (fieldPath != null && fieldPath.startsWith("header.")) {
            String rest = fieldPath.substring("header.".length());
            if (rest.endsWith(".token")) {
                rest = rest.substring(0, rest.length() - ".token".length());
            }
            if (!rest.isEmpty()) {
                return rest;
            }
        }
        return fieldName == null ? "" : fieldName;
    }

    private static List<String> buildCandidateNeedles(ReplacementSpec rep) {
        List<String> needles = new ArrayList<>();
        if (rep.literalValue != null && !rep.literalValue.isEmpty()) {
            needles.add(rep.literalValue);
        }
        if (rep.encodedVariants != null) {
            for (String v : rep.encodedVariants) {
                if (v != null && !v.isEmpty() && !needles.contains(v)) {
                    needles.add(v);
                }
            }
        }
        return Collections.unmodifiableList(needles);
    }

    public static void runOnTreeThread(Runnable task) {
        if (task == null) {
            return;
        }
        if (SwingUtilities.isEventDispatchThread() || GuiPackage.getInstance() == null) {
            task.run();
            return;
        }
        try {
            SwingUtilities.invokeAndWait(task);
        } catch (InterruptedException ie) {
            Thread.currentThread().interrupt();
        } catch (InvocationTargetException ite) {
            Throwable cause = ite.getCause();
            if (cause instanceof RuntimeException) {
                throw (RuntimeException) cause;
            }
            throw new RuntimeException(cause);
        }
    }
}
