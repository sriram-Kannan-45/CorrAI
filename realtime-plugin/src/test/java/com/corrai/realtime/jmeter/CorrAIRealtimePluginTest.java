package com.corrai.realtime.jmeter;

import com.corrai.realtime.jmeter.LiveModels.CorrelationSummary;
import com.corrai.realtime.jmeter.LiveModels.RealtimeFilterConfig;
import com.corrai.realtime.jmeter.LiveModels.SampleAnalysisResponse;
import com.corrai.realtime.jmeter.LiveTreeMutator.MutationRecord;
import com.corrai.realtime.jmeter.RealTimeCorrelationController.RecordingPlanSetup;
import java.io.File;
import java.io.FileOutputStream;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Enumeration;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.ServiceLoader;
import javax.swing.JMenuItem;
import javax.swing.tree.TreeNode;
import org.apache.jmeter.control.LoopController;
import org.apache.jmeter.control.TransactionController;
import org.apache.jmeter.extractor.HtmlExtractor;
import org.apache.jmeter.extractor.json.jsonpath.JSONPostProcessor;
import org.apache.jmeter.gui.plugin.MenuCreator;
import org.apache.jmeter.gui.plugin.MenuCreator.MENU_LOCATION;
import org.apache.jmeter.gui.tree.JMeterTreeModel;
import org.apache.jmeter.gui.tree.JMeterTreeNode;
import org.apache.jmeter.protocol.http.control.CacheManager;
import org.apache.jmeter.protocol.http.control.CookieManager;
import org.apache.jmeter.protocol.http.control.Header;
import org.apache.jmeter.protocol.http.control.HeaderManager;
import org.apache.jmeter.protocol.http.control.RecordingController;
import org.apache.jmeter.protocol.http.proxy.ProxyControl;
import org.apache.jmeter.protocol.http.sampler.HTTPSampleResult;
import org.apache.jmeter.protocol.http.sampler.HTTPSamplerProxy;
import org.apache.jmeter.protocol.http.util.HTTPArgument;
import org.apache.jmeter.save.SaveService;
import org.apache.jmeter.testelement.TestElement;
import org.apache.jmeter.testelement.TestPlan;
import org.apache.jmeter.threads.ThreadGroup;
import org.apache.jmeter.util.JMeterUtils;
import org.apache.jorphan.collections.HashTree;
import org.apache.jorphan.collections.ListedHashTree;
import org.apache.jorphan.collections.SearchByClass;

/**
 * Integration test for corrai-realtime-plugin.jar against Apache JMeter 5.6.3 APIs and live-worker.
 */
public final class CorrAIRealtimePluginTest {

    public static void main(String[] args) throws Exception {
        if (args.length < 3) {
            throw new IllegalArgumentException(
                    "Usage: CorrAIRealtimePluginTest <jmeterHome> <exePath> <outDir>");
        }
        File jmeterHome = new File(args[0]);
        File exePath = new File(args[1]);
        File outDir = new File(args[2]);
        outDir.mkdirs();

        JMeterUtils.setJMeterHome(jmeterHome.getAbsolutePath());
        JMeterUtils.loadJMeterProperties(
                new File(new File(jmeterHome, "bin"), "jmeter.properties").getAbsolutePath());
        JMeterUtils.initLocale();
        SaveService.loadProperties();

        try {
            runAllTests(jmeterHome, exePath, outDir);
        } catch (Throwable t) {
            t.printStackTrace();
            System.exit(1);
        }
        System.exit(0);
    }

    private static void runAllTests(File jmeterHome, File exePath, File outDir) throws Exception {
        boolean foundCreator = false;
        for (MenuCreator mc : ServiceLoader.load(MenuCreator.class)) {
            if (mc instanceof CorrAIRealtimeMenuCreator) {
                foundCreator = true;
                JMenuItem[] tools = mc.getMenuItemsAtLocation(MENU_LOCATION.TOOLS);
                assertTrue(
                        tools != null
                                && tools.length == 1
                                && "CorrAI Real-Time Auto-Correlation...".equals(tools[0].getText()),
                        "Unexpected real-time TOOLS menu item");
                assertTrue(
                        mc.getMenuItemsAtLocation(MENU_LOCATION.FILE).length == 0,
                        "Expected 0 FILE menu items");
            }
        }
        assertTrue(foundCreator, "CorrAIRealtimeMenuCreator not discovered via ServiceLoader!");
        System.out.println("[PASS] Real-time ServiceLoader + MenuCreator verified.");

        // 2. Recorder Listener GUI creation & non-recursive modifyTestElement check
        CorrAIRecorderListenerGui listenerGui = new CorrAIRecorderListenerGui();
        TestElement createdListener = listenerGui.createTestElement();
        assertTrue(
                createdListener instanceof CorrAIRecorderListener,
                "Expected CorrAIRecorderListener from GUI");
        listenerGui.configure(createdListener);
        listenerGui.modifyTestElement(createdListener);
        System.out.println("[PASS] CorrAIRecorderListenerGui verified (no recursion).");

        // 3. One-click Test Plan recording setup verification (and idempotence on existing plan)
        JMeterTreeModel treeModel = new JMeterTreeModel();
        RealTimeCorrelationController ctrl = RealTimeCorrelationController.getInstance();
        RecordingPlanSetup setup = ctrl.ensureRecordingPlanSetup(treeModel, 8899);
        RecordingPlanSetup setupSecond = ctrl.ensureRecordingPlanSetup(treeModel, 8899);
        assertTrue(setupSecond.proxyNode == setup.proxyNode, "Expected ProxyControl reuse");
        assertTrue(
                collectChildElements(setup.proxyNode, CorrAIRecorderListener.class).size() == 1,
                "Expected exactly 1 CorrAIRecorderListener under ProxyControl");
        listenerGui.modifyTestElement(
                collectChildElements(setup.proxyNode, CorrAIRecorderListener.class).get(0));
        assertTrue(!treeModel.getNodesOfType(ThreadGroup.class).isEmpty(), "Missing ThreadGroup");
        assertTrue(!treeModel.getNodesOfType(CookieManager.class).isEmpty(), "Missing CookieManager");
        assertTrue(!treeModel.getNodesOfType(CacheManager.class).isEmpty(), "Missing CacheManager");
        assertTrue(
                !treeModel.getNodesOfType(RecordingController.class).isEmpty(),
                "Missing RecordingController");
        assertTrue(!treeModel.getNodesOfType(ProxyControl.class).isEmpty(), "Missing ProxyControl");
        assertTrue(
                setup.proxyControl.getPort() == 8899,
                "Expected ProxyControl port 8899, got " + setup.proxyControl.getPort());
        assertTrue(
                setup.proxyControl.getTarget() == setup.recordingControllerNode,
                "Expected ProxyControl target pointing at RecordingController");
        assertTrue(
                hasChildOfType(setup.proxyNode, CorrAIRecorderListener.class),
                "Expected CorrAIRecorderListener attached under ProxyControl");
        System.out.println("[PASS] Auto-setup of recording Test Plan verified.");

        // 3b. Verify user-created ThreadGroup + TransactionController + ProxyControl target preservation
        JMeterTreeModel customModel = new JMeterTreeModel();
        JMeterTreeNode customPlan = customModel.getNodesOfType(TestPlan.class).get(0);
        ThreadGroup customTg = new ThreadGroup();
        customTg.setName("My Thread Group");
        LoopController customLoop = new LoopController();
        customLoop.setLoops(1);
        customTg.setSamplerController(customLoop);
        customTg.setProperty(TestElement.GUI_CLASS, "org.apache.jmeter.threads.gui.ThreadGroupGui");
        customTg.setProperty(TestElement.TEST_CLASS, ThreadGroup.class.getName());
        JMeterTreeNode customTgNode = customModel.addComponent(customTg, customPlan);

        TransactionController txLaunch = new TransactionController();
        txLaunch.setName("T01_Launch");
        txLaunch.setProperty(
                TestElement.GUI_CLASS, "org.apache.jmeter.control.gui.TransactionControllerGui");
        txLaunch.setProperty(TestElement.TEST_CLASS, TransactionController.class.getName());
        JMeterTreeNode txLaunchNode = customModel.addComponent(txLaunch, customTgNode);

        ProxyControl userProxy = new ProxyControl();
        userProxy.setName("HTTP(S) Test Script Recorder");
        userProxy.setPort(9090);
        userProxy.setProperty(
                TestElement.GUI_CLASS,
                "org.apache.jmeter.protocol.http.proxy.gui.ProxyControlGui");
        userProxy.setProperty(TestElement.TEST_CLASS, ProxyControl.class.getName());
        JMeterTreeNode userProxyNode = customModel.addComponent(userProxy, customPlan);
        userProxy.setPort(9090);
        userProxy.setTarget(txLaunchNode);

        RecordingPlanSetup customSetup = ctrl.ensureRecordingPlanSetup(customModel, 8888);
        assertTrue(customSetup.proxyNode == userProxyNode, "Expected user's ProxyControl preserved");
        assertTrue(
                userProxy.getPort() == 9090,
                "Expected user's custom proxy port 9090 preserved, got " + userProxy.getPort());
        assertTrue(
                userProxy.getTarget() == txLaunchNode,
                "Expected user's TransactionController target preserved");
        assertTrue(
                customModel.getNodesOfType(RecordingController.class).isEmpty(),
                "Expected no unwanted RecordingController forced when user targeted a TransactionController");
        assertTrue(
                hasChildOfType(userProxyNode, CorrAIRecorderListener.class),
                "Expected CorrAIRecorderListener attached under user's ProxyControl");
        System.out.println("[PASS] User ThreadGroup + TransactionController + custom target preservation verified.");

        // 4. End-to-end live-worker correlation during simulated HTTP recording
        LiveEngineClient client = new LiveEngineClient(line -> {});
        try {
            RealtimeFilterConfig filterCfg = new RealtimeFilterConfig();
            filterCfg.detectClientFunctions = false;
            filterCfg.preferCssAndBoundary = true;
            client.start(exePath, null, filterCfg);

            LiveTreeMutator mutator = new LiveTreeMutator();
            List<MutationRecord> history = new ArrayList<>();
            Map<String, CorrelationSummary> corrsById = new LinkedHashMap<>();
            List<SampleAnalysisResponse> responses = new ArrayList<>();

            final SampleAnalysisResponse[] lastResp = new SampleAnalysisResponse[1];
            SampleTreeCoordinator livePairer =
                    new SampleTreeCoordinator(
                            (payload, node) -> {
                                try {
                                    SampleAnalysisResponse resp = client.processSample(payload);
                                    lastResp[0] = resp;
                                    responses.add(resp);
                                    for (CorrelationSummary cs : resp.correlations) {
                                        corrsById.put(cs.id, cs);
                                    }
                                } catch (Exception ex) {
                                    throw new RuntimeException(ex);
                                }
                            });

            // Step 1: 01_GET_Login (HTML with hidden csrf_token)
            HTTPSamplerProxy s1 = makeSampler("01_GET_Login", "GET", "app.example.local", 8080, "/login");
            JMeterTreeNode n1 = treeModel.addComponent(s1, setup.recordingControllerNode);
            HTTPSampleResult r1 =
                    makeResult(
                            "01_GET_Login",
                            "GET",
                            "http://app.example.local:8080/login",
                            "",
                            "Host: app.example.local\n",
                            "HTTP/1.1 200 OK\nContent-Type: text/html; charset=utf-8\n",
                            "<html><body><form>"
                                    + "<input type=\"hidden\" name=\"csrf_token\" value=\"rt_csrf_91a8b7c6d5\"/>"
                                    + "</form></body></html>");
            livePairer.onSampleOccurred(treeModel, r1);
            livePairer.onSamplerNodeInserted(treeModel, n1);
            mutator.applyAnalysis(treeModel, lastResp[0], livePairer.getPairedNodesSnapshot(), history);

            // Step 2: 02_POST_Login (uses csrf_token, returns JSON sessionToken + bookingRef)
            HTTPSamplerProxy s2 = makeSampler("02_POST_Login", "POST", "app.example.local", 8080, "/api/login");
            s2.getArguments().addArgument(new HTTPArgument("csrf_token", "rt_csrf_91a8b7c6d5", true));
            s2.getArguments().addArgument(new HTTPArgument("username", "alice", true));
            JMeterTreeNode n2 = treeModel.addComponent(s2, setup.recordingControllerNode);
            HTTPSampleResult r2 =
                    makeResult(
                            "02_POST_Login",
                            "POST",
                            "http://app.example.local:8080/api/login",
                            "csrf_token=rt_csrf_91a8b7c6d5&username=alice",
                            "Host: app.example.local\nContent-Type: application/x-www-form-urlencoded\n",
                            "HTTP/1.1 200 OK\nContent-Type: application/json\n",
                            "{\"sessionToken\":\"eyJ_live_tok_8899\",\"bookingRef\":\"BK-778899\"}");
            // Insert node FIRST this time to prove order-independence!
            livePairer.onSamplerNodeInserted(treeModel, n2);
            livePairer.onSampleOccurred(treeModel, r2);
            mutator.applyAnalysis(treeModel, lastResp[0], livePairer.getPairedNodesSnapshot(), history);

            // Verify HtmlExtractor added to n1 and s2 form param correlated immediately
            assertTrue(
                    hasChildOfType(n1, HtmlExtractor.class),
                    "Expected HtmlExtractor added under 01_GET_Login");
            String csrfValAfterS2 = getArgValue(s2, "csrf_token");
            assertTrue(
                    csrfValAfterS2.contains("${") && !csrfValAfterS2.contains("rt_csrf_91a8b7c6d5"),
                    "Expected 02_POST_Login csrf_token to be correlated, got: " + csrfValAfterS2);

            // Step 3: 03_GET_Booking (path has bookingRef, HeaderManager has Bearer sessionToken)
            HTTPSamplerProxy s3 =
                    makeSampler(
                            "03_GET_Booking",
                            "GET",
                            "app.example.local",
                            8080,
                            "/api/bookings/BK-778899");
            JMeterTreeNode n3 = treeModel.addComponent(s3, setup.recordingControllerNode);
            HeaderManager hm3 = new HeaderManager();
            hm3.setName("HTTP Header Manager");
            hm3.setProperty(TestElement.GUI_CLASS, "org.apache.jmeter.protocol.http.gui.HeaderPanel");
            hm3.setProperty(TestElement.TEST_CLASS, HeaderManager.class.getName());
            hm3.add(new Header("Authorization", "Bearer eyJ_live_tok_8899"));
            treeModel.addComponent(hm3, n3);

            HTTPSampleResult r3 =
                    makeResult(
                            "03_GET_Booking",
                            "GET",
                            "http://app.example.local:8080/api/bookings/BK-778899",
                            "",
                            "Host: app.example.local\nAuthorization: Bearer eyJ_live_tok_8899\n",
                            "HTTP/1.1 200 OK\nContent-Type: application/json\n",
                            "{\"status\":\"confirmed\"}");
            livePairer.onSampleOccurred(treeModel, r3);
            livePairer.onSamplerNodeInserted(treeModel, n3);
            mutator.applyAnalysis(treeModel, lastResp[0], livePairer.getPairedNodesSnapshot(), history);

            List<JSONPostProcessor> jsonExtractorsAfterS3 =
                    collectChildElements(n2, JSONPostProcessor.class);
            assertTrue(
                    jsonExtractorsAfterS3.size() == 2,
                    "Expected 2 JSONPostProcessors under 02_POST_Login, found "
                            + jsonExtractorsAfterS3.size());
            assertTrue(
                    s3.getPath().contains("${") && !s3.getPath().contains("BK-778899"),
                    "Expected 03_GET_Booking path to be correlated, got: " + s3.getPath());
            String authHdrAfterS3 = hm3.getFirstHeaderNamed("Authorization").getValue();
            assertTrue(
                    authHdrAfterS3.startsWith("Bearer ${")
                            && !authHdrAfterS3.contains("eyJ_live_tok_8899"),
                    "Expected Authorization header correlated, got: " + authHdrAfterS3);

            // Step 4: 04_POST_Confirm (reuses bookingRef in raw JSON body -> must NOT create duplicate extractor)
            HTTPSamplerProxy s4 =
                    makeSampler("04_POST_Confirm", "POST", "app.example.local", 8080, "/api/confirm");
            s4.setPostBodyRaw(true);
            s4.addNonEncodedArgument(
                    "", "{\"bookingId\":\"BK-778899\",\"csrf\":\"rt_csrf_91a8b7c6d5\"}", "");
            JMeterTreeNode n4 = treeModel.addComponent(s4, setup.recordingControllerNode);
            HTTPSampleResult r4 =
                    makeResult(
                            "04_POST_Confirm",
                            "POST",
                            "http://app.example.local:8080/api/confirm",
                            "{\"bookingId\":\"BK-778899\",\"csrf\":\"rt_csrf_91a8b7c6d5\"}",
                            "Host: app.example.local\nContent-Type: application/json\n",
                            "HTTP/1.1 200 OK\nContent-Type: application/json\n",
                            "{\"ok\":true}");
            livePairer.onSampleOccurred(treeModel, r4);
            livePairer.onSamplerNodeInserted(treeModel, n4);
            mutator.applyAnalysis(treeModel, lastResp[0], livePairer.getPairedNodesSnapshot(), history);

            assertTrue(
                    collectChildElements(n2, JSONPostProcessor.class).size() == 2,
                    "Expected no duplicate JSONPostProcessors after 04_POST_Confirm");
            String body4 = s4.getArguments().getArgument(0).getValue();
            assertTrue(
                    !body4.contains("BK-778899") && !body4.contains("rt_csrf_91a8b7c6d5"),
                    "Expected raw JSON body in 04_POST_Confirm correlated (sampleId="
                            + lastResp[0].sampleId
                            + ", kept="
                            + lastResp[0].kept
                            + ", filterRule="
                            + lastResp[0].filterRule
                            + ", reps="
                            + lastResp[0].replacements.size()
                            + ", warnings="
                            + lastResp[0].warnings
                            + "), got: "
                            + body4);

            // 5. Save and reload Test Plan via JMeter SaveService
            File savedJmx = new File(outDir, "realtime_correlated.jmx");
            ListedHashTree saveable = unwrapTreeModel(treeModel);
            try (FileOutputStream fos = new FileOutputStream(savedJmx)) {
                SaveService.saveTree(saveable, fos);
            }
            HashTree reloaded = SaveService.loadTree(savedJmx);
            SearchByClass<HtmlExtractor> htmlSearch = new SearchByClass<>(HtmlExtractor.class);
            reloaded.traverse(htmlSearch);
            assertTrue(
                    htmlSearch.getSearchResults().size() == 1,
                    "Expected 1 HtmlExtractor in saved JMX, found "
                            + htmlSearch.getSearchResults().size());
            SearchByClass<JSONPostProcessor> jsonSearch = new SearchByClass<>(JSONPostProcessor.class);
            reloaded.traverse(jsonSearch);
            assertTrue(
                    jsonSearch.getSearchResults().size() == 2,
                    "Expected 2 JSONPostProcessors in saved JMX, found "
                            + jsonSearch.getSearchResults().size());
            System.out.println("[PASS] Real-time correlation + SaveService JMX round-trip verified.");

            // 6. Test per-correlation revert (CSRF correlation)
            String csrfCorrId = null;
            for (CorrelationSummary cs : corrsById.values()) {
                if ("HtmlExtractor".equals(cs.extractorType)) {
                    csrfCorrId = cs.id;
                    break;
                }
            }
            assertTrue(csrfCorrId != null, "Expected CSRF CorrelationSummary");
            int reverted = mutator.revertCorrelation(treeModel, csrfCorrId, history);
            assertTrue(reverted >= 2, "Expected >=2 revert actions for CSRF correlation");
            assertTrue(
                    !hasChildOfType(n1, HtmlExtractor.class),
                    "Expected HtmlExtractor removed after revert");
            assertTrue(
                    "rt_csrf_91a8b7c6d5".equals(getArgValue(s2, "csrf_token")),
                    "Expected 02_POST_Login csrf_token restored after revert");
            assertTrue(
                    s4.getArguments().getArgument(0).getValue().contains("rt_csrf_91a8b7c6d5")
                            && !s4.getArguments().getArgument(0).getValue().contains("BK-778899"),
                    "Expected 04_POST_Confirm CSRF restored while keeping bookingRef correlated");

            // 7. Export reports & stop session cleanly
            Map<String, String> reportPaths = client.exportReports(outDir).paths;
            assertTrue(
                    new File(reportPaths.get("report_html")).isFile(),
                    "Missing realtime_report.html");
            assertTrue(
                    new File(reportPaths.get("report_csv")).isFile(),
                    "Missing realtime_report.csv");
            client.stopSession();
            System.out.println("[PASS] Revert + HTML/CSV report export + live-worker shutdown verified.");
        } finally {
            client.shutdown();
        }
    }

    private static HTTPSamplerProxy makeSampler(
            String name, String method, String host, int port, String path) {
        HTTPSamplerProxy sampler = new HTTPSamplerProxy();
        sampler.setName(name);
        sampler.setEnabled(true);
        sampler.setProperty(
                TestElement.GUI_CLASS,
                "org.apache.jmeter.protocol.http.control.gui.HttpTestSampleGui");
        sampler.setProperty(TestElement.TEST_CLASS, HTTPSamplerProxy.class.getName());
        sampler.setMethod(method);
        sampler.setProtocol("http");
        sampler.setDomain(host);
        sampler.setPort(port);
        sampler.setPath(path);
        return sampler;
    }

    private static HTTPSampleResult makeResult(
            String label,
            String method,
            String url,
            String queryString,
            String reqHeaders,
            String respHeaders,
            String respBody)
            throws Exception {
        HTTPSampleResult r = new HTTPSampleResult();
        r.sampleStart();
        r.setSampleLabel(label);
        r.setHTTPMethod(method);
        r.setURL(new URL(url));
        r.setQueryString(queryString);
        r.setRequestHeaders(reqHeaders);
        r.setResponseHeaders(respHeaders);
        r.setResponseCode("200");
        r.setResponseMessage("OK");
        r.setSuccessful(true);
        r.setDataType("text");
        r.setEncodingAndType("UTF-8");
        r.setResponseData(respBody.getBytes(StandardCharsets.UTF_8));
        r.sampleEnd();
        return r;
    }

    private static boolean hasChildOfType(JMeterTreeNode parent, Class<?> type) {
        return !collectChildElements(parent, type).isEmpty();
    }

    @SuppressWarnings("unchecked")
    private static <T> List<T> collectChildElements(JMeterTreeNode parent, Class<T> type) {
        List<T> found = new ArrayList<>();
        Enumeration<TreeNode> children = parent.children();
        while (children.hasMoreElements()) {
            TreeNode child = children.nextElement();
            if (child instanceof JMeterTreeNode) {
                Object userObj = ((JMeterTreeNode) child).getUserObject();
                if (type.isInstance(userObj)) {
                    found.add((T) userObj);
                }
            }
        }
        return found;
    }

    private static String getArgValue(HTTPSamplerProxy sampler, String name) {
        for (int i = 0; i < sampler.getArguments().getArgumentCount(); i++) {
            if (name.equals(sampler.getArguments().getArgument(i).getName())) {
                return sampler.getArguments().getArgument(i).getValue();
            }
        }
        return "";
    }

    private static ListedHashTree unwrapTreeModel(JMeterTreeModel model) {
        ListedHashTree rootTree = new ListedHashTree();
        JMeterTreeNode root = (JMeterTreeNode) model.getRoot();
        Enumeration<TreeNode> topChildren = root.children();
        while (topChildren.hasMoreElements()) {
            JMeterTreeNode child = (JMeterTreeNode) topChildren.nextElement();
            copySubtree(child, rootTree);
        }
        return rootTree;
    }

    private static void copySubtree(JMeterTreeNode node, HashTree targetTree) {
        TestElement el = node.getTestElement();
        HashTree subTree = targetTree.add(el);
        Enumeration<TreeNode> children = node.children();
        while (children.hasMoreElements()) {
            JMeterTreeNode child = (JMeterTreeNode) children.nextElement();
            copySubtree(child, subTree);
        }
    }

    private static void assertTrue(boolean condition, String msg) {
        if (!condition) {
            throw new AssertionError(msg);
        }
    }
}
