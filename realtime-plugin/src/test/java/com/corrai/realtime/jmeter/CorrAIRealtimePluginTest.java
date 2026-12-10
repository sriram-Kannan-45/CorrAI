package com.corrai.realtime.jmeter;

import com.corrai.realtime.jmeter.LiveModels.CorrelationSummary;
import com.corrai.realtime.jmeter.LiveModels.RealtimeFilterConfig;
import com.corrai.realtime.jmeter.LiveModels.SampleAnalysisResponse;
import com.corrai.realtime.jmeter.LiveTreeMutator.LiveSessionState;
import com.corrai.realtime.jmeter.LiveTreeMutator.MutationRecord;
import com.corrai.realtime.jmeter.RealTimeCorrelationController.RecordingPlanSetup;
import java.io.File;
import java.io.FileOutputStream;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.Enumeration;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.ServiceLoader;
import javax.swing.JMenuItem;
import org.apache.jmeter.config.CSVDataSet;
import org.apache.jmeter.config.ConfigTestElement;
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
                        tools != null && tools.length == 0,
                        "Expected 0 TOOLS menu items (background-only real-time engine)");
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

        // 8. End-to-end live naming convention (SCR01 / SCR01_T01 / SCR01_T01_R01),
        //    deferred Test Plan UDVs (no *_thread/*_iteration/dp_rampup vars),
        //    simple 1-3 digit non-correlation, & .jpg/.png/.css asset filtering
        JMeterTreeModel namedModel = new JMeterTreeModel();
        JMeterTreeNode namedPlanNode = namedModel.getNodesOfType(TestPlan.class).get(0);
        ThreadGroup recTg = new ThreadGroup();
        recTg.setName("Thread Group");
        recTg.setNumThreads(1);
        recTg.setRampUp(1);
        LoopController recLoop = new LoopController();
        recLoop.setLoops(1);
        recTg.setSamplerController(recLoop);
        recTg.setProperty(TestElement.GUI_CLASS, "org.apache.jmeter.threads.gui.ThreadGroupGui");
        recTg.setProperty(TestElement.TEST_CLASS, ThreadGroup.class.getName());
        JMeterTreeNode recTgNode = namedModel.addComponent(recTg, namedPlanNode);

        TransactionController tx1 = new TransactionController();
        tx1.setName("Launch");
        tx1.setProperty(
                TestElement.GUI_CLASS, "org.apache.jmeter.control.gui.TransactionControllerGui");
        tx1.setProperty(TestElement.TEST_CLASS, TransactionController.class.getName());
        JMeterTreeNode tx1Node = namedModel.addComponent(tx1, recTgNode);

        TransactionController tx2 = new TransactionController();
        tx2.setName("Login");
        tx2.setProperty(
                TestElement.GUI_CLASS, "org.apache.jmeter.control.gui.TransactionControllerGui");
        tx2.setProperty(TestElement.TEST_CLASS, TransactionController.class.getName());
        JMeterTreeNode tx2Node = namedModel.addComponent(tx2, recTgNode);

        LiveEngineClient namedClient = new LiveEngineClient(line -> {});
        try {
            RealtimeFilterConfig fullCfg = new RealtimeFilterConfig();
            fullCfg.autoNaming = true;
            fullCfg.autoParameterize = true;
            fullCfg.removeFilteredSamplers = true;
            fullCfg.scriptPrefix = "SCR01";
            fullCfg.transactionPattern = "{tg}_T{nn}";
            fullCfg.samplerPattern = "{tg}_T{nn}_R{seq}";
            fullCfg.paramMode = "csv";
            fullCfg.csvFilename = "data/users.csv";
            namedClient.start(exePath, null, fullCfg);

            LiveTreeMutator fullMutator = new LiveTreeMutator();
            LiveSessionState sessionState = new LiveSessionState();
            File csvBase = new File(outDir, "named-live-script");
            csvBase.mkdirs();
            sessionState.csvBaseDirOverride = csvBase;
            List<MutationRecord> namedHistory = new ArrayList<>();
            final SampleAnalysisResponse[] latest = new SampleAnalysisResponse[1];
            SampleTreeCoordinator namedPairer =
                    new SampleTreeCoordinator(
                            (payload, node) -> {
                                try {
                                    latest[0] = namedClient.processSample(payload);
                                } catch (Exception ex) {
                                    throw new RuntimeException(ex);
                                }
                            });

            // 8a: Flow 1 -> /login (includes simple 1, 10, 100 in HTML so we verify they are ignored)
            HTTPSamplerProxy nS1 =
                    makeSampler("/login-1", "GET", "shop.example.local", 443, "/login");
            nS1.setProtocol("https");
            JMeterTreeNode nN1 = namedModel.addComponent(nS1, tx1Node);
            HTTPSampleResult nR1 =
                    makeResult(
                            "/login-1",
                            "GET",
                            "https://shop.example.local/login",
                            "",
                            "Host: shop.example.local\n",
                            "HTTP/1.1 200 OK\nContent-Type: text/html\n",
                            "<html><body>"
                                    + "<input type=\"hidden\" name=\"csrf\" value=\"RT_CSRF_99\"/>"
                                    + "<input type=\"hidden\" name=\"page\" value=\"1\"/>"
                                    + "<input type=\"hidden\" name=\"limit\" value=\"10\"/>"
                                    + "<input type=\"hidden\" name=\"code\" value=\"100\"/>"
                                    + "</body></html>");
            namedPairer.onSampleOccurred(namedModel, nR1);
            namedPairer.onSamplerNodeInserted(namedModel, nN1);
            fullMutator.applyAnalysis(
                    namedModel,
                    latest[0],
                    namedPairer.getPairedNodesSnapshot(),
                    namedHistory,
                    sessionState,
                    fullCfg);

            // 8b: Static .css AND .jpg noise -> must be removed live without bumping R02!
            HTTPSamplerProxy cssNoise =
                    makeSampler("/site.css-2", "GET", "shop.example.local", 443, "/site.css");
            cssNoise.setProtocol("https");
            JMeterTreeNode cssNode = namedModel.addComponent(cssNoise, tx1Node);
            HTTPSampleResult cssRes =
                    makeResult(
                            "/site.css-2",
                            "GET",
                            "https://shop.example.local/site.css",
                            "",
                            "Host: shop.example.local\n",
                            "HTTP/1.1 200 OK\nContent-Type: text/css\n",
                            "body{}");
            namedPairer.onSampleOccurred(namedModel, cssRes);
            namedPairer.onSamplerNodeInserted(namedModel, cssNode);
            fullMutator.applyAnalysis(
                    namedModel,
                    latest[0],
                    namedPairer.getPairedNodesSnapshot(),
                    namedHistory,
                    sessionState,
                    fullCfg);
            assertTrue(cssNode.getParent() == null, "Expected static .css sampler removed cleanly");

            HTTPSamplerProxy jpgNoise =
                    makeSampler("/iphone1.jpg-3", "GET", "shop.example.local", 443, "/iphone1.jpg");
            jpgNoise.setProtocol("https");
            JMeterTreeNode jpgNode = namedModel.addComponent(jpgNoise, tx1Node);
            HTTPSampleResult jpgRes =
                    makeResult(
                            "/iphone1.jpg-3",
                            "GET",
                            "https://shop.example.local/iphone1.jpg",
                            "",
                            "Host: shop.example.local\n",
                            "HTTP/1.1 200 OK\nContent-Type: image/jpeg\n",
                            "binary");
            namedPairer.onSampleOccurred(namedModel, jpgRes);
            namedPairer.onSamplerNodeInserted(namedModel, jpgNode);
            fullMutator.applyAnalysis(
                    namedModel,
                    latest[0],
                    namedPairer.getPairedNodesSnapshot(),
                    namedHistory,
                    sessionState,
                    fullCfg);
            assertTrue(jpgNode.getParent() == null, "Expected static .jpg sampler removed cleanly");

            // Also simulate an unpaired residual .png node left by async race -> swept on Stop!
            HTTPSamplerProxy pngResidual =
                    makeSampler("/banner.png-4", "GET", "shop.example.local", 443, "/banner.png");
            pngResidual.setProtocol("https");
            JMeterTreeNode pngNode = namedModel.addComponent(pngResidual, tx1Node);
            namedPairer.onSamplerNodeInserted(namedModel, pngNode);

            // 8c: Flow 2 (Login) -> /api/login with user inputs, dynamic csrf, AND simple 1/10/100
            HTTPSamplerProxy nS2 =
                    makeSampler("/api/login-5", "POST", "shop.example.local", 443, "/api/login");
            nS2.setProtocol("https");
            nS2.getArguments().addArgument(new HTTPArgument("username", "alice", true));
            nS2.getArguments().addArgument(new HTTPArgument("password", "secret99", true));
            nS2.getArguments().addArgument(new HTTPArgument("csrf", "RT_CSRF_99", true));
            nS2.getArguments().addArgument(new HTTPArgument("page", "1", true));
            nS2.getArguments().addArgument(new HTTPArgument("limit", "10", true));
            nS2.getArguments().addArgument(new HTTPArgument("code", "100", true));
            JMeterTreeNode nN2 = namedModel.addComponent(nS2, tx2Node);
            HTTPSampleResult nR2 =
                    makeResult(
                            "/api/login-5",
                            "POST",
                            "https://shop.example.local/api/login",
                            "username=alice&password=secret99&csrf=RT_CSRF_99&page=1&limit=10&code=100",
                            "Host: shop.example.local\nContent-Type: application/x-www-form-urlencoded\n",
                            "HTTP/1.1 200 OK\nContent-Type: application/json\n",
                            "{\"ok\":true,\"altCsrf\":\"RT_CSRF_99\"}");
            namedPairer.onSampleOccurred(namedModel, nR2);
            namedPairer.onSamplerNodeInserted(namedModel, nN2);
            fullMutator.applyAnalysis(
                    namedModel,
                    latest[0],
                    namedPairer.getPairedNodesSnapshot(),
                    namedHistory,
                    sessionState,
                    fullCfg);

            // BEFORE recording stops: TestPlan MUST NOT have UDVs yet (prevents ValueReplacer corruption)
            TestPlan tp = (TestPlan) namedPlanNode.getUserObject();
            Map<String, String> liveUdvs = tp.getUserDefinedVariables();
            assertTrue(
                    !liveUdvs.containsKey("SCR01_thread")
                            && !liveUdvs.containsKey("SCR01_iteration")
                            && !liveUdvs.containsKey("dp_rampup"),
                    "Thread/iteration/rampup UDVs must NOT exist on TestPlan while recording is active");

            // Simple 1/10/100 MUST remain untouched literals (never correlated!)
            assertTrue("1".equals(getArgValue(nS2, "page")), "Expected simple '1' not correlated");
            assertTrue("10".equals(getArgValue(nS2, "limit")), "Expected simple '10' not correlated");
            assertTrue("100".equals(getArgValue(nS2, "code")), "Expected simple '100' not correlated");

            // Also verify echoed-value deduplication & sampler thread/rampup/iteration scrub:
            // nS2's response echoed RT_CSRF_99 under a different JSON key ("altCsrf"),
            // and nS3 re-sends RT_CSRF_99 while also containing accidental ${dp_rampup}/${SCR01_thread} refs.
            HTTPSamplerProxy nS3 =
                    makeSampler("/api/profile-6", "GET", "shop.example.local", 443, "/api/profile?p=${dp_rampup}");
            nS3.setProtocol("https");
            nS3.getArguments().addArgument(new HTTPArgument("token", "RT_CSRF_99", true));
            nS3.getArguments().addArgument(new HTTPArgument("step", "${SCR01_thread}", true));
            JMeterTreeNode nN3 = namedModel.addComponent(nS3, tx2Node);
            HTTPSampleResult nR3 =
                    makeResult(
                            "/api/profile-6",
                            "GET",
                            "https://shop.example.local/api/profile?token=RT_CSRF_99",
                            "",
                            "Host: shop.example.local\n",
                            "HTTP/1.1 200 OK\nContent-Type: application/json\n",
                            "{\"ok\":true,\"altCsrf\":\"RT_CSRF_99\"}");
            namedPairer.onSampleOccurred(namedModel, nR3);
            namedPairer.onSamplerNodeInserted(namedModel, nN3);
            fullMutator.applyAnalysis(
                    namedModel,
                    latest[0],
                    namedPairer.getPairedNodesSnapshot(),
                    namedHistory,
                    sessionState,
                    fullCfg);

            // Recording stops -> finalizeSessionOnStop sweeps residual .png, configures ThreadGroup & UDVs
            int sweptOnStop =
                    fullMutator.finalizeSessionOnStop(
                            namedModel,
                            sessionState,
                            fullCfg,
                            namedPairer.getRecordedSamplerNodesSnapshot());
            assertTrue(sweptOnStop == 1, "Expected 1 residual .png node swept on Stop, got " + sweptOnStop);
            assertTrue(pngNode.getParent() == null, "Expected residual .png node removed on Stop");

            // Assert naming convention: SCR01 / SCR01_T01 / SCR01_T01_R01 / SCR01_T02 / SCR01_T02_R01
            assertTrue("SCR01".equals(recTg.getName()), "Expected ThreadGroup SCR01, got " + recTg.getName());
            assertTrue(
                    "SCR01_T01".equals(tx1.getName()),
                    "Expected SCR01_T01, got " + tx1.getName());
            assertTrue(
                    "SCR01_T01_R01".equals(nS1.getName()),
                    "Expected SCR01_T01_R01, got " + nS1.getName());
            assertTrue(
                    "SCR01_T02".equals(tx2.getName()),
                    "Expected SCR01_T02, got " + tx2.getName());
            assertTrue(
                    "SCR01_T02_R01".equals(nS2.getName()),
                    "Expected SCR01_T02_R01, got " + nS2.getName());
            assertTrue(
                    "SCR01_T02_R02".equals(nS3.getName()),
                    "Expected SCR01_T02_R02, got " + nS3.getName());

            // Assert ThreadGroup variables are set ONLY ONCE inside ThreadGroup and scrubbed from all samplers!
            assertTrue(
                    "${SCR01_thread}".equals(recTg.getPropertyAsString(ThreadGroup.NUM_THREADS)),
                    "Expected ${SCR01_thread} on ThreadGroup");
            assertTrue(
                    "${dp_rampup}".equals(recTg.getPropertyAsString(ThreadGroup.RAMP_TIME)),
                    "Expected ${dp_rampup} on ThreadGroup");
            assertTrue(
                    "${SCR01_iteration}"
                            .equals(
                                    ((LoopController) recTg.getSamplerController())
                                            .getPropertyAsString(LoopController.LOOPS)),
                    "Expected ${SCR01_iteration} on ThreadGroup LoopController");
            assertTrue(!nS1.getPath().contains("SCR01_")
                            && !nS2.getPath().contains("dp_rampup")
                            && !nS3.getPath().contains("dp_rampup")
                            && "1".equals(getArgValue(nS3, "step")),
                    "ThreadGroup variables must ONLY exist in ThreadGroup, never in any sampler");

            // Assert TestPlan UDVs added cleanly AFTER Stop, plus stash/restore works on subsequent recordings
            assertTrue("".equals(nS1.getDomain()) && "".equals(nS2.getDomain()), "Expected sampler domain inherited from HTTP Request Defaults");
            Map<String, String> udvs = tp.getUserDefinedVariables();
            assertTrue("1".equals(udvs.get("SCR01_thread")), "Expected SCR01_thread UDV");
            assertTrue("1".equals(udvs.get("SCR01_iteration")), "Expected SCR01_iteration UDV");
            assertTrue("1".equals(udvs.get("dp_rampup")), "Expected dp_rampup UDV");
            assertTrue("shop.example.local".equals(udvs.get("dp_host")), "Expected dp_host UDV");
            assertTrue("443".equals(udvs.get("dp_port")), "Expected dp_port UDV");
            assertTrue("https".equals(udvs.get("dp_protocol")), "Expected dp_protocol UDV");

            // Verify only ONE HtmlExtractor exists for RT_CSRF_99 even across multiple reuses (no duplicates!)
            assertTrue(
                    namedModel.getNodesOfType(HtmlExtractor.class).size() == 1,
                    "Expected exactly 1 HtmlExtractor (no duplicate correlation for same value/var)");

            // Verify stashing conflicting UDVs on a subsequent recording removes them from TestPlan while recording
            fullMutator.stashRecordingConflictingUdvs(namedModel, sessionState);
            assertTrue(
                    !tp.getUserDefinedVariables().containsKey("SCR01_thread")
                            && !tp.getUserDefinedVariables().containsKey("dp_rampup")
                            && !tp.getUserDefinedVariables().containsKey("dp_host"),
                    "Expected conflicting UDVs stashed out of TestPlan during active recording");
            fullMutator.finalizeSessionOnStop(
                    namedModel, sessionState, fullCfg, namedPairer.getRecordedSamplerNodesSnapshot());
            assertTrue(
                    "1".equals(tp.getUserDefinedVariables().get("SCR01_thread"))
                            && "1".equals(tp.getUserDefinedVariables().get("dp_rampup"))
                            && "shop.example.local".equals(tp.getUserDefinedVariables().get("dp_host")),
                    "Expected stashed UDVs restored cleanly on stop");

            assertTrue("${dc_csrf_token}".equals(getArgValue(nS3, "token")), "Expected nS3 token to reuse ${dc_csrf_token}");
            assertTrue(
                    namedModel.getNodesOfType(org.apache.jmeter.extractor.json.jsonpath.JSONPostProcessor.class).isEmpty(),
                    "Must NOT create a duplicate JSONPostProcessor for echoed altCsrf=RT_CSRF_99");

            // 8d: POST JSON response -> POST raw JSON request body (even when SampleResult.getQueryString() is empty!)
            HTTPSamplerProxy postInit =
                    makeSampler("/api/init-7", "POST", "shop.example.local", 443, "/api/init");
            postInit.setProtocol("https");
            JMeterTreeNode postInitNode = namedModel.addComponent(postInit, tx2Node);
            HTTPSampleResult postInitRes =
                    makeResult(
                            "/api/init-7",
                            "POST",
                            "https://shop.example.local/api/init",
                            "",
                            "Host: shop.example.local\n",
                            "HTTP/1.1 200 OK\nContent-Type: application/json\n",
                            "{\"userId\":\"482910\",\"accountNo\":\"ACC-7721\"}");
            namedPairer.onSampleOccurred(namedModel, postInitRes);
            namedPairer.onSamplerNodeInserted(namedModel, postInitNode);
            fullMutator.applyAnalysis(
                    namedModel,
                    latest[0],
                    namedPairer.getPairedNodesSnapshot(),
                    namedHistory,
                    sessionState,
                    fullCfg);

            HTTPSamplerProxy postOrder =
                    makeSampler("/api/checkout-8", "POST", "shop.example.local", 443, "/api/checkout");
            postOrder.setProtocol("https");
            postOrder.setPostBodyRaw(true);
            postOrder.getArguments().addArgument(
                    new HTTPArgument(
                            "",
                            "{\"userId\":\"482910\",\"accountNo\":\"ACC-7721\",\"username\":\"alice\"}",
                            false));
            JMeterTreeNode postOrderNode = namedModel.addComponent(postOrder, tx2Node);
            // Simulate JMeter ProxyControl SampleResult leaving queryString empty "" on raw POST JSON
            HTTPSampleResult postOrderRes =
                    makeResult(
                            "/api/checkout-8",
                            "POST",
                            "https://shop.example.local/api/checkout",
                            "",
                            "Host: shop.example.local\nContent-Type: application/json\n",
                            "HTTP/1.1 200 OK\nContent-Type: application/json\n",
                            "{\"done\":true}");
            namedPairer.onSampleOccurred(namedModel, postOrderRes);
            namedPairer.onSamplerNodeInserted(namedModel, postOrderNode);
            fullMutator.applyAnalysis(
                    namedModel,
                    latest[0],
                    namedPairer.getPairedNodesSnapshot(),
                    namedHistory,
                    sessionState,
                    fullCfg);

            String mutatedRawBody = postOrder.getArguments().getArgument(0).getValue();
            assertTrue(
                    mutatedRawBody.contains("${dc_user_id}")
                            && mutatedRawBody.contains("${dc_account_no}")
                            && mutatedRawBody.contains("${dp_username}")
                            && !mutatedRawBody.contains("482910")
                            && !mutatedRawBody.contains("ACC-7721"),
                    "Expected POST JSON body correlated + parameterized, got: " + mutatedRawBody);
            assertTrue(
                    collectChildElements(postInitNode, JSONPostProcessor.class).size() == 2,
                    "Expected 2 JSONPostProcessors under POST /api/init");

            // 8e: JSON scalar string `"Auth_token: YWRtaW4xNzk3NDM0\n"` -> `"tokenp_=YWRtaW4xNzk3NDM0"` in POST JSON body
            HTTPSamplerProxy dbLogin =
                    makeSampler("/db/login-9", "POST", "shop.example.local", 443, "/db/login");
            dbLogin.setProtocol("https");
            JMeterTreeNode dbLoginNode = namedModel.addComponent(dbLogin, tx2Node);
            HTTPSampleResult dbLoginRes =
                    makeResult(
                            "/db/login-9",
                            "POST",
                            "https://shop.example.local/db/login",
                            "",
                            "Host: shop.example.local\n",
                            "HTTP/1.1 200 OK\nContent-Type: application/json\n",
                            "\"Auth_token: YWRtaW4xNzk3NDM0\\n\"");
            namedPairer.onSampleOccurred(namedModel, dbLoginRes);
            namedPairer.onSamplerNodeInserted(namedModel, dbLoginNode);
            fullMutator.applyAnalysis(
                    namedModel,
                    latest[0],
                    namedPairer.getPairedNodesSnapshot(),
                    namedHistory,
                    sessionState,
                    fullCfg);

            HTTPSamplerProxy dbViewCart =
                    makeSampler("/db/viewcart-10", "POST", "shop.example.local", 443, "/db/viewcart");
            dbViewCart.setProtocol("https");
            dbViewCart.setPostBodyRaw(true);
            dbViewCart.getArguments().addArgument(
                    new HTTPArgument(
                            "",
                            "{\"cookie\":\"tokenp_=YWRtaW4xNzk3NDM0\",\"flag\":true}",
                            false));
            JMeterTreeNode dbViewCartNode = namedModel.addComponent(dbViewCart, tx2Node);
            HTTPSampleResult dbViewCartRes =
                    makeResult(
                            "/db/viewcart-10",
                            "POST",
                            "https://shop.example.local/db/viewcart",
                            "",
                            "Host: shop.example.local\nContent-Type: application/json\n",
                            "HTTP/1.1 200 OK\nContent-Type: application/json\n",
                            "{\"Items\":[]}");
            namedPairer.onSampleOccurred(namedModel, dbViewCartRes);
            namedPairer.onSamplerNodeInserted(namedModel, dbViewCartNode);
            fullMutator.applyAnalysis(
                    namedModel,
                    latest[0],
                    namedPairer.getPairedNodesSnapshot(),
                    namedHistory,
                    sessionState,
                    fullCfg);

            String mutatedDbCart = dbViewCart.getArguments().getArgument(0).getValue();
            assertTrue(
                    mutatedDbCart.contains("\"cookie\":\"tokenp_=${dc_auth_token}\"")
                            && !mutatedDbCart.contains("YWRtaW4xNzk3NDM0"),
                    "Expected tokenp_=YWRtaW4xNzk3NDM0 correlated in JSON body, got: " + mutatedDbCart);
            assertTrue(
                    !collectChildElements(
                                    dbLoginNode,
                                    org.apache.jmeter.extractor.BoundaryExtractor.class)
                            .isEmpty()
                            || !collectChildElements(
                                    dbLoginNode,
                                    org.apache.jmeter.extractor.RegexExtractor.class)
                            .isEmpty(),
                    "Expected extractor added under /db/login for dc_auth_token");

            assertTrue(!namedModel.getNodesOfType(ConfigTestElement.class).isEmpty(), "Expected HTTP Request Defaults");
            assertTrue("${dp_username}".equals(getArgValue(nS2, "username")), "Expected dp_username parameter");
            assertTrue("${dp_password}".equals(getArgValue(nS2, "password")), "Expected dp_password parameter");
            assertTrue("${dc_csrf_token}".equals(getArgValue(nS2, "csrf")), "Expected dc_csrf_token correlation");
            assertTrue(!namedModel.getNodesOfType(CSVDataSet.class).isEmpty(), "Expected CSVDataSet under TestPlan");
            CSVDataSet liveCsv = (CSVDataSet) namedModel.getNodesOfType(CSVDataSet.class).get(0).getUserObject();
            assertTrue(
                    "${dp_filepath}/data/users.csv".equals(liveCsv.getPropertyAsString("filename")),
                    "Unexpected live CSVDataSet filename: " + liveCsv.getPropertyAsString("filename"));
            assertTrue(
                    "dp_username,dp_password".equals(liveCsv.getPropertyAsString("variableNames")),
                    "Unexpected live CSVDataSet variableNames: "
                            + liveCsv.getPropertyAsString("variableNames"));
            File writtenUsersCsv = new File(new File(csvBase, "data"), "users.csv");
            assertTrue(writtenUsersCsv.isFile(), "Missing generated users.csv at " + writtenUsersCsv);
            String csvText = new String(Files.readAllBytes(writtenUsersCsv.toPath()), StandardCharsets.UTF_8);
            assertTrue(
                    csvText.contains("dp_username,dp_password")
                            && csvText.contains("alice,secret99"),
                    "Unexpected users.csv contents: " + csvText);

            // Save & reload TestPlan JMX with HttpDefaults & CSVDataSet to guarantee valid XML
            File namedJmx = new File(csvBase, "named_param_correlated.jmx");
            try (FileOutputStream fos = new FileOutputStream(namedJmx)) {
                SaveService.saveTree(unwrapTreeModel(namedModel), fos);
            }
            HashTree reloadedNamed = SaveService.loadTree(namedJmx);
            SearchByClass<CSVDataSet> csvSearch = new SearchByClass<>(CSVDataSet.class);
            reloadedNamed.traverse(csvSearch);
            assertTrue(csvSearch.getSearchResults().size() == 1, "Expected 1 CSVDataSet in saved JMX");
            namedClient.stopSession();
            System.out.println("[PASS] Live SCR01 / SCR01_T01 / SCR01_T01_R01 naming + deferred UDVs + asset filtering + CSVDataSet verified.");
        } finally {
            namedClient.shutdown();
        }

        // 9. Cross-request parameterization (non-response values passed from request to request)
        //    vs response-sourced dynamic correlation + separate identification in CSVDataSet & JMX
        JMeterTreeModel crossModel = new JMeterTreeModel();
        JMeterTreeNode crossPlan = crossModel.getNodesOfType(TestPlan.class).get(0);
        ThreadGroup crossTg = new ThreadGroup();
        crossTg.setName("Thread Group");
        crossTg.setNumThreads(1);
        crossTg.setRampUp(1);
        LoopController crossLoop = new LoopController();
        crossLoop.setLoops(1);
        crossTg.setSamplerController(crossLoop);
        crossTg.setProperty(TestElement.GUI_CLASS, "org.apache.jmeter.threads.gui.ThreadGroupGui");
        crossTg.setProperty(TestElement.TEST_CLASS, ThreadGroup.class.getName());
        JMeterTreeNode crossTgNode = crossModel.addComponent(crossTg, crossPlan);

        TransactionController crossTx = new TransactionController();
        crossTx.setName("Checkout");
        crossTx.setProperty(
                TestElement.GUI_CLASS, "org.apache.jmeter.control.gui.TransactionControllerGui");
        crossTx.setProperty(TestElement.TEST_CLASS, TransactionController.class.getName());
        JMeterTreeNode crossTxNode = crossModel.addComponent(crossTx, crossTgNode);

        LiveEngineClient crossClient = new LiveEngineClient(line -> {});
        try {
            RealtimeFilterConfig crossCfg = new RealtimeFilterConfig();
            crossCfg.autoNaming = true;
            crossCfg.autoParameterize = true;
            crossCfg.paramMode = "csv";
            crossCfg.csvFilename = "data/users.csv";
            crossClient.start(exePath, null, crossCfg);

            LiveTreeMutator crossMutator = new LiveTreeMutator();
            LiveSessionState crossState = new LiveSessionState();
            File crossBase = new File(outDir, "cross-param-script");
            crossBase.mkdirs();
            crossState.csvBaseDirOverride = crossBase;
            List<MutationRecord> crossHistory = new ArrayList<>();
            final SampleAnalysisResponse[] crossResp = new SampleAnalysisResponse[1];
            SampleTreeCoordinator crossPairer =
                    new SampleTreeCoordinator(
                            (payload, node) -> {
                                try {
                                    crossResp[0] = crossClient.processSample(payload);
                                } catch (Exception ex) {
                                    throw new RuntimeException(ex);
                                }
                            });

            // Step 9a: GET /catalog returns sessionId
            HTTPSamplerProxy cS1 =
                    makeSampler("/catalog-1", "GET", "shop.example.local", 443, "/catalog");
            cS1.setProtocol("https");
            JMeterTreeNode cN1 = crossModel.addComponent(cS1, crossTxNode);
            HTTPSampleResult cR1 =
                    makeResult(
                            "/catalog-1",
                            "GET",
                            "https://shop.example.local/catalog",
                            "",
                            "Host: shop.example.local\n",
                            "HTTP/1.1 200 OK\nContent-Type: application/json\n",
                            "{\"sessionId\":\"LIVE_SESS_7711\"}");
            crossPairer.onSampleOccurred(crossModel, cR1);
            crossPairer.onSamplerNodeInserted(crossModel, cN1);
            crossMutator.applyAnalysis(
                    crossModel,
                    crossResp[0],
                    crossPairer.getPairedNodesSnapshot(),
                    crossHistory,
                    crossState,
                    crossCfg);

            // Step 9b: POST /cart sends LIVE_SESS_7711 + non-response couponCode & branchCode
            HTTPSamplerProxy cS2 =
                    makeSampler("/cart-2", "POST", "shop.example.local", 443, "/cart");
            cS2.setProtocol("https");
            cS2.setPostBodyRaw(true);
            cS2.getArguments()
                    .addArgument(
                            new HTTPArgument(
                                    "",
                                    "{\"sessionId\":\"LIVE_SESS_7711\",\"couponCode\":\"SAVE2026\",\"branchCode\":\"NYC-404\"}",
                                    false));
            JMeterTreeNode cN2 = crossModel.addComponent(cS2, crossTxNode);
            HTTPSampleResult cR2 =
                    makeResult(
                            "/cart-2",
                            "POST",
                            "https://shop.example.local/cart",
                            "",
                            "Host: shop.example.local\nContent-Type: application/json\n",
                            "HTTP/1.1 200 OK\nContent-Type: application/json\n",
                            "{\"altSession\":\"LIVE_SESS_7711\",\"ok\":true}");
            crossPairer.onSampleOccurred(crossModel, cR2);
            crossPairer.onSamplerNodeInserted(crossModel, cN2);
            crossMutator.applyAnalysis(
                    crossModel,
                    crossResp[0],
                    crossPairer.getPairedNodesSnapshot(),
                    crossHistory,
                    crossState,
                    crossCfg);

            // Step 9c: POST /checkout reuses LIVE_SESS_7711 + passes SAVE2026 & NYC-404 from /cart
            HTTPSamplerProxy cS3 =
                    makeSampler("/checkout-3", "POST", "shop.example.local", 443, "/checkout");
            cS3.setProtocol("https");
            cS3.setPostBodyRaw(true);
            cS3.getArguments()
                    .addArgument(
                            new HTTPArgument(
                                    "",
                                    "{\"session\":\"LIVE_SESS_7711\",\"coupon\":\"SAVE2026\",\"branch\":\"NYC-404\"}",
                                    false));
            JMeterTreeNode cN3 = crossModel.addComponent(cS3, crossTxNode);
            HTTPSampleResult cR3 =
                    makeResult(
                            "/checkout-3",
                            "POST",
                            "https://shop.example.local/checkout",
                            "",
                            "Host: shop.example.local\nContent-Type: application/json\n",
                            "HTTP/1.1 200 OK\nContent-Type: application/json\n",
                            "{\"done\":true}");
            crossPairer.onSampleOccurred(crossModel, cR3);
            crossPairer.onSamplerNodeInserted(crossModel, cN3);
            crossMutator.applyAnalysis(
                    crossModel,
                    crossResp[0],
                    crossPairer.getPairedNodesSnapshot(),
                    crossHistory,
                    crossState,
                    crossCfg);

            assertTrue(
                    collectChildElements(cN1, JSONPostProcessor.class).size() == 1,
                    "Expected 1 JSONPostProcessor under /catalog (no duplicate extractor)");
            String cartBody = cS2.getArguments().getArgument(0).getValue();
            String checkoutBody = cS3.getArguments().getArgument(0).getValue();
            assertTrue(
                    cartBody.contains("${dc_session_id}")
                            && cartBody.contains("${dp_coupon_code}")
                            && cartBody.contains("${dp_branch_code}")
                            && !cartBody.contains("SAVE2026")
                            && !cartBody.contains("NYC-404"),
                    "Expected /cart retroactively parameterized & correlated, got: " + cartBody);
            assertTrue(
                    checkoutBody.contains("${dc_session_id}")
                            && checkoutBody.contains("${dp_coupon_code}")
                            && checkoutBody.contains("${dp_branch_code}")
                            && !checkoutBody.contains("SAVE2026")
                            && !checkoutBody.contains("NYC-404"),
                    "Expected /checkout parameterized & correlated, got: " + checkoutBody);

            CSVDataSet crossCsv =
                    (CSVDataSet) crossModel.getNodesOfType(CSVDataSet.class).get(0).getUserObject();
            assertTrue(
                    "dp_coupon_code,dp_branch_code"
                            .equals(crossCsv.getPropertyAsString("variableNames")),
                    "Expected dp_coupon_code,dp_branch_code in CSVDataSet, got: "
                            + crossCsv.getPropertyAsString("variableNames"));

            String dynCorrId = "rt_corr_0";
            for (LiveModels.ReplacementSpec rep : crossResp[0].replacements) {
                if (!rep.isParameter && !rep.isClientFunction) {
                    dynCorrId = rep.correlationId;
                    break;
                }
            }
            crossClient.revertCorrelation(dynCorrId);
            crossClient.stopSession();
            System.out.println("[PASS] Cross-request parameterization vs response-sourced dynamic correlation verified.");
        } finally {
            crossClient.shutdown();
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
        Enumeration<?> children = parent.children();
        while (children.hasMoreElements()) {
            Object child = children.nextElement();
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
        Enumeration<?> topChildren = root.children();
        while (topChildren.hasMoreElements()) {
            JMeterTreeNode child = (JMeterTreeNode) topChildren.nextElement();
            copySubtree(child, rootTree);
        }
        return rootTree;
    }

    private static void copySubtree(JMeterTreeNode node, HashTree targetTree) {
        TestElement el = node.getTestElement();
        HashTree subTree = targetTree.add(el);
        Enumeration<?> children = node.children();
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
