package com.corrai.realtime.jmeter;

import com.corrai.realtime.jmeter.LiveModels.LiveSamplePayload;
import java.net.URL;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Deque;
import java.util.Enumeration;
import java.util.IdentityHashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;
import java.util.function.BiConsumer;
import javax.swing.tree.TreeNode;
import org.apache.jmeter.config.Argument;
import org.apache.jmeter.config.Arguments;
import org.apache.jmeter.gui.tree.JMeterTreeModel;
import org.apache.jmeter.gui.tree.JMeterTreeNode;
import org.apache.jmeter.protocol.http.control.CookieManager;
import org.apache.jmeter.protocol.http.control.Header;
import org.apache.jmeter.protocol.http.control.HeaderManager;
import org.apache.jmeter.protocol.http.sampler.HTTPSampleResult;
import org.apache.jmeter.protocol.http.sampler.HTTPSamplerBase;
import org.apache.jmeter.samplers.SampleResult;

/**
 * Pairs {@code ProxyControl}'s synchronous {@code sampleOccurred} event with the asynchronous
 * EDT insertion of the corresponding {@code HTTPSamplerBase} node into {@link JMeterTreeModel}.
 */
public final class SampleTreeCoordinator {

    private static final long UNPAIRED_FLUSH_DELAY_MS = 2500L;

    private static final class PendingSample {
        final LiveSamplePayload payload;
        final String label;
        final String method;
        final String pathHint;

        PendingSample(
                LiveSamplePayload payload, String label, String method, String pathHint) {
            this.payload = payload;
            this.label = label;
            this.method = method;
            this.pathHint = pathHint;
        }
    }

    private static final class PendingNode {
        final JMeterTreeNode node;
        final String label;
        final String method;
        final String pathHint;

        PendingNode(JMeterTreeNode node, String label, String method, String pathHint) {
            this.node = node;
            this.label = label;
            this.method = method;
            this.pathHint = pathHint;
        }
    }

    private final Object lock = new Object();
    private final Deque<PendingSample> pendingSamples = new ArrayDeque<>();
    private final Deque<PendingNode> pendingNodes = new ArrayDeque<>();
    private final Map<String, JMeterTreeNode> pairedNodes = new LinkedHashMap<>();
    private final List<JMeterTreeNode> recordedSamplerNodes = new ArrayList<>();
    private final Set<JMeterTreeNode> recordedSamplerNodeSet =
            Collections.newSetFromMap(new IdentityHashMap<>());
    private final Map<String, String> lastRedirectParentByThread = new LinkedHashMap<>();
    private final BiConsumer<LiveSamplePayload, JMeterTreeNode> pairedConsumer;
    private final ScheduledExecutorService flushTimer =
            Executors.newSingleThreadScheduledExecutor(
                    r -> {
                        Thread t = new Thread(r, "CorrAI-SamplePairFlush");
                        t.setDaemon(true);
                        return t;
                    });
    private int seqCounter = 0;

    public SampleTreeCoordinator(BiConsumer<LiveSamplePayload, JMeterTreeNode> pairedConsumer) {
        this.pairedConsumer = pairedConsumer;
    }

    public void reset() {
        synchronized (lock) {
            pendingSamples.clear();
            pendingNodes.clear();
            pairedNodes.clear();
            recordedSamplerNodes.clear();
            recordedSamplerNodeSet.clear();
            lastRedirectParentByThread.clear();
            seqCounter = 0;
        }
    }

    public void shutdown() {
        flushTimer.shutdownNow();
    }

    public Map<String, JMeterTreeNode> getPairedNodesSnapshot() {
        synchronized (lock) {
            return new LinkedHashMap<>(pairedNodes);
        }
    }

    public List<JMeterTreeNode> getRecordedSamplerNodesSnapshot() {
        synchronized (lock) {
            return new ArrayList<>(recordedSamplerNodes);
        }
    }

    public void onSampleOccurred(JMeterTreeModel treeModel, SampleResult result) {
        if (result == null) {
            return;
        }
        int seq;
        synchronized (lock) {
            seq = ++seqCounter;
        }
        LiveSamplePayload payload = buildPayload(result, "s_" + seq, seq, null);
        String label = payload.label == null ? "" : payload.label;
        if (payload.filteredByJMeter) {
            dispatchPaired(payload, null);
            return;
        }

        String method = payload.method == null ? "" : payload.method;
        String pathHint = extractPathHint(payload.url);

        JMeterTreeNode matchedNode = null;
        synchronized (lock) {
            PendingNode match = findMatchingNode(label, method, pathHint);
            if (match != null) {
                pendingNodes.remove(match);
                matchedNode = match.node;
                pairedNodes.put(payload.sampleId, matchedNode);
            } else {
                PendingSample pending = new PendingSample(payload, label, method, pathHint);
                pendingSamples.addLast(pending);
                flushTimer.schedule(
                        () -> flushIfStillPending(treeModel, pending),
                        UNPAIRED_FLUSH_DELAY_MS,
                        TimeUnit.MILLISECONDS);
            }
        }

        if (matchedNode != null) {
            enrichFromSamplerNode(treeModel, matchedNode, payload);
            linkRedirectParentIfNeeded(payload);
            dispatchPaired(payload, matchedNode);
        }
    }

    public void onSamplerNodeInserted(JMeterTreeModel treeModel, JMeterTreeNode node) {
        if (node == null || !(node.getUserObject() instanceof HTTPSamplerBase)) {
            return;
        }
        HTTPSamplerBase sampler = (HTTPSamplerBase) node.getUserObject();
        String label = sampler.getName() == null ? "" : sampler.getName();
        String method = sampler.getMethod() == null ? "" : sampler.getMethod();
        String pathHint = extractPathHint(sampler.getPath());

        PendingSample matchedSample = null;
        synchronized (lock) {
            if (recordedSamplerNodeSet.add(node)) {
                recordedSamplerNodes.add(node);
            }
            matchedSample = findMatchingSample(label, method, pathHint);
            if (matchedSample != null) {
                pendingSamples.remove(matchedSample);
                pairedNodes.put(matchedSample.payload.sampleId, node);
            } else {
                pendingNodes.addLast(new PendingNode(node, label, method, pathHint));
                while (pendingNodes.size() > 200) {
                    pendingNodes.removeFirst();
                }
            }
        }

        if (matchedSample != null) {
            enrichFromSamplerNode(treeModel, node, matchedSample.payload);
            linkRedirectParentIfNeeded(matchedSample.payload);
            dispatchPaired(matchedSample.payload, node);
        }
    }

    private void linkRedirectParentIfNeeded(LiveSamplePayload payload) {
        if (payload == null) {
            return;
        }
        String threadKey = payload.threadName == null ? "" : payload.threadName;
        synchronized (lock) {
            if (payload.disabledRedirectHop) {
                if (payload.parentSampleId == null || payload.parentSampleId.isEmpty()) {
                    payload.parentSampleId = lastRedirectParentByThread.get(threadKey);
                }
                return;
            }
            if (isRedirectCode(payload.rc)) {
                lastRedirectParentByThread.put(threadKey, payload.sampleId);
            } else {
                lastRedirectParentByThread.remove(threadKey);
            }
        }
    }

    private static boolean isRedirectCode(String rc) {
        if (rc == null) {
            return false;
        }
        String c = rc.trim();
        return "301".equals(c)
                || "302".equals(c)
                || "303".equals(c)
                || "307".equals(c)
                || "308".equals(c);
    }

    private void flushIfStillPending(JMeterTreeModel treeModel, PendingSample pending) {
        boolean removed;
        synchronized (lock) {
            removed = pendingSamples.remove(pending);
        }
        if (removed) {
            pending.payload.hasCookieManager = treeHasCookieManager(treeModel, null);
            dispatchPaired(pending.payload, null);
        }
    }

    private void dispatchPaired(LiveSamplePayload payload, JMeterTreeNode node) {
        if (pairedConsumer != null) {
            pairedConsumer.accept(payload, node);
        }
    }

    private PendingNode findMatchingNode(String label, String method, String pathHint) {
        for (PendingNode n : pendingNodes) {
            if (!label.isEmpty() && label.equals(n.label)) {
                return n;
            }
        }
        String normLabel = stripNumericLabelSuffix(label);
        for (PendingNode n : pendingNodes) {
            if (!normLabel.isEmpty() && normLabel.equals(stripNumericLabelSuffix(n.label))) {
                return n;
            }
        }
        for (PendingNode n : pendingNodes) {
            if (!method.isEmpty()
                    && method.equalsIgnoreCase(n.method)
                    && !pathHint.isEmpty()
                    && pathHint.equals(n.pathHint)) {
                return n;
            }
        }
        return null;
    }

    private PendingSample findMatchingSample(String label, String method, String pathHint) {
        for (PendingSample s : pendingSamples) {
            if (!label.isEmpty() && label.equals(s.label)) {
                return s;
            }
        }
        String normLabel = stripNumericLabelSuffix(label);
        for (PendingSample s : pendingSamples) {
            if (!normLabel.isEmpty() && normLabel.equals(stripNumericLabelSuffix(s.label))) {
                return s;
            }
        }
        for (PendingSample s : pendingSamples) {
            if (!method.isEmpty()
                    && method.equalsIgnoreCase(s.method)
                    && !pathHint.isEmpty()
                    && pathHint.equals(s.pathHint)) {
                return s;
            }
        }
        return null;
    }

    private static String stripNumericLabelSuffix(String label) {
        if (label == null || label.isEmpty()) {
            return "";
        }
        return label.replaceFirst("-\\d+$", "");
    }

    private static void enrichFromSamplerNode(
            JMeterTreeModel treeModel, JMeterTreeNode node, LiveSamplePayload payload) {
        if (node == null || !(node.getUserObject() instanceof HTTPSamplerBase)) {
            return;
        }
        HTTPSamplerBase sampler = (HTTPSamplerBase) node.getUserObject();
        String comment = sampler.getComment() == null ? "" : sampler.getComment();
        payload.disabledRedirectHop =
                !sampler.isEnabled() && comment.contains("Detected a redirect");
        payload.hasCookieManager = treeHasCookieManager(treeModel, node);

        String samplerMethod = sampler.getMethod() == null ? "" : sampler.getMethod().trim();
        if ((payload.method == null || payload.method.isEmpty()) && !samplerMethod.isEmpty()) {
            payload.method = samplerMethod;
        }

        // Preserve request body from HTTPSamplerBase when JMeter HTTPSampleResult.getQueryString() omits POST/raw payload
        Arguments args = sampler.getArguments();
        if (args != null && args.getArgumentCount() > 0) {
            boolean rawBody = sampler.getPostBodyRaw();
            String firstArgName = args.getArgument(0) != null && args.getArgument(0).getName() != null
                    ? args.getArgument(0).getName().trim()
                    : "";
            boolean treatAsRawBody = rawBody || (args.getArgumentCount() == 1 && firstArgName.isEmpty());
            StringBuilder bodyBuf = new StringBuilder();
            for (int i = 0; i < args.getArgumentCount(); i++) {
                Argument arg = args.getArgument(i);
                if (arg == null) {
                    continue;
                }
                String aVal = arg.getValue() == null ? "" : arg.getValue();
                if (treatAsRawBody) {
                    bodyBuf.append(aVal);
                } else {
                    String aName = arg.getName() == null ? "" : arg.getName();
                    if (bodyBuf.length() > 0) {
                        bodyBuf.append('&');
                    }
                    try {
                        bodyBuf.append(URLEncoder.encode(aName, StandardCharsets.UTF_8.name()))
                                .append('=')
                                .append(URLEncoder.encode(aVal, StandardCharsets.UTF_8.name()));
                    } catch (Exception ignored) {
                        bodyBuf.append(aName).append('=').append(aVal);
                    }
                }
            }
            String extracted = bodyBuf.toString();
            String curQs = payload.queryString == null ? "" : payload.queryString.trim();
            boolean isWriteMethod =
                    "POST".equalsIgnoreCase(samplerMethod)
                            || "PUT".equalsIgnoreCase(samplerMethod)
                            || "PATCH".equalsIgnoreCase(samplerMethod)
                            || "DELETE".equalsIgnoreCase(samplerMethod);
            if (!extracted.isEmpty()) {
                if (curQs.isEmpty()) {
                    payload.queryString = extracted;
                } else if (treatAsRawBody && isWriteMethod && !curQs.equals(extracted.trim())) {
                    if (payload.url != null && !payload.url.contains("?")) {
                        payload.url = payload.url + "?" + curQs;
                    }
                    payload.queryString = extracted;
                }
            }
        }

        // Ensure Content-Type / custom headers from sampler HeaderManager are visible to Python
        StringBuilder extraHeaders = new StringBuilder();
        String curReqHeaders = payload.requestHeaderRaw == null ? "" : payload.requestHeaderRaw;
        Enumeration<?> children = node.children();
        while (children.hasMoreElements()) {
            Object child = children.nextElement();
            if (child instanceof JMeterTreeNode
                    && ((JMeterTreeNode) child).getUserObject() instanceof HeaderManager) {
                HeaderManager hm = (HeaderManager) ((JMeterTreeNode) child).getUserObject();
                for (int i = 0; i < hm.size(); i++) {
                    Header h = hm.get(i);
                    if (h == null || h.getName() == null || h.getValue() == null) {
                        continue;
                    }
                    String hn = h.getName().trim();
                    if (!hn.isEmpty()
                            && !curReqHeaders.toLowerCase(java.util.Locale.ROOT)
                                    .contains(hn.toLowerCase(java.util.Locale.ROOT) + ":")) {
                        extraHeaders.append(hn).append(": ").append(h.getValue()).append('\n');
                    }
                }
            }
        }
        if (extraHeaders.length() > 0) {
            payload.requestHeaderRaw =
                    curReqHeaders.isEmpty()
                            ? extraHeaders.toString()
                            : (curReqHeaders.endsWith("\n")
                                    ? curReqHeaders + extraHeaders
                                    : curReqHeaders + "\n" + extraHeaders);
        }
    }

    private static boolean treeHasCookieManager(
            JMeterTreeModel treeModel, JMeterTreeNode contextNode) {
        if (treeModel == null) {
            return true;
        }
        if (contextNode != null) {
            TreeNode cur = contextNode.getParent();
            while (cur instanceof JMeterTreeNode) {
                JMeterTreeNode jCur = (JMeterTreeNode) cur;
                if (hasDirectCookieManagerChild(jCur)) {
                    return true;
                }
                cur = cur.getParent();
            }
        }
        try {
            return !treeModel.getNodesOfType(CookieManager.class).isEmpty();
        } catch (Exception ignored) {
            return false;
        }
    }

    private static boolean hasDirectCookieManagerChild(JMeterTreeNode parent) {
        Enumeration<?> children = parent.children();
        while (children.hasMoreElements()) {
            Object c = children.nextElement();
            if (c instanceof JMeterTreeNode
                    && ((JMeterTreeNode) c).getUserObject() instanceof CookieManager) {
                return true;
            }
        }
        return false;
    }

    public static LiveSamplePayload buildPayload(
            SampleResult result, String sampleId, int seq, String parentSampleId) {
        LiveSamplePayload p = new LiveSamplePayload();
        p.sampleId = sampleId;
        p.seq = seq;
        p.ts = result.getTimeStamp();
        p.t = result.getTime();
        String label = result.getSampleLabel() == null ? "" : result.getSampleLabel();
        p.label = label;
        p.filteredByJMeter = label.startsWith("[") && label.endsWith("]");
        p.rc = result.getResponseCode() == null ? "" : result.getResponseCode();
        p.rm = result.getResponseMessage() == null ? "" : result.getResponseMessage();
        p.threadName = result.getThreadName() == null ? "" : result.getThreadName();
        p.success = result.isSuccessful();
        URL urlObj = result.getURL();
        p.url = urlObj != null ? urlObj.toExternalForm() : result.getUrlAsString();
        if (p.url == null) {
            p.url = "";
        }
        p.requestHeaderRaw =
                result.getRequestHeaders() == null ? "" : result.getRequestHeaders();
        p.responseHeaderRaw =
                result.getResponseHeaders() == null ? "" : result.getResponseHeaders();
        p.responseData =
                result.getResponseDataAsString() == null ? "" : result.getResponseDataAsString();
        p.samplerData = result.getSamplerData() == null ? "" : result.getSamplerData();
        p.parentSampleId = parentSampleId;

        if (result instanceof HTTPSampleResult) {
            HTTPSampleResult hr = (HTTPSampleResult) result;
            p.method = hr.getHTTPMethod() == null ? "" : hr.getHTTPMethod();
            p.queryString = hr.getQueryString() == null ? "" : hr.getQueryString();
            p.cookies = hr.getCookies() == null ? "" : hr.getCookies();
        } else {
            p.method = "";
            p.queryString = "";
            p.cookies = "";
        }

        SampleResult[] subs = result.getSubResults();
        if (subs != null) {
            for (int i = 0; i < subs.length; i++) {
                if (subs[i] != null) {
                    p.subresults.add(buildPayload(subs[i], sampleId + "_sub" + (i + 1), seq, sampleId));
                }
            }
        }
        return p;
    }

    private static String extractPathHint(String urlOrPath) {
        if (urlOrPath == null || urlOrPath.isEmpty()) {
            return "";
        }
        int schemeIdx = urlOrPath.indexOf("://");
        String path = urlOrPath;
        if (schemeIdx >= 0) {
            int slashIdx = urlOrPath.indexOf('/', schemeIdx + 3);
            path = slashIdx >= 0 ? urlOrPath.substring(slashIdx) : "/";
        }
        int qIdx = path.indexOf('?');
        if (qIdx >= 0) {
            path = path.substring(0, qIdx);
        }
        int hashIdx = path.indexOf('#');
        if (hashIdx >= 0) {
            path = path.substring(0, hashIdx);
        }
        int semiIdx = path.indexOf(';');
        if (semiIdx >= 0) {
            path = path.substring(0, semiIdx);
        }
        if (path.length() > 1 && path.endsWith("/")) {
            path = path.substring(0, path.length() - 1);
        }
        return path;
    }
}
