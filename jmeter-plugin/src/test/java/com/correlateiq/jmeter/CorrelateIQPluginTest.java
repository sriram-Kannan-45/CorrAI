package com.correlateiq.jmeter;

import com.correlateiq.jmeter.CorrelateIQRunner.RequestSpec;
import com.correlateiq.jmeter.CorrelateIQRunner.RunResult;
import java.io.File;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.Collection;
import java.util.List;
import java.util.Map;
import java.util.ServiceLoader;
import javax.swing.JMenuItem;
import org.apache.jmeter.assertions.ResponseAssertion;
import org.apache.jmeter.config.CSVDataSet;
import org.apache.jmeter.config.ConfigTestElement;
import org.apache.jmeter.control.TransactionController;
import org.apache.jmeter.extractor.RegexExtractor;
import org.apache.jmeter.extractor.json.jsonpath.JSONPostProcessor;
import org.apache.jmeter.gui.plugin.MenuCreator;
import org.apache.jmeter.gui.plugin.MenuCreator.MENU_LOCATION;
import org.apache.jmeter.protocol.http.control.CacheManager;
import org.apache.jmeter.protocol.http.control.CookieManager;
import org.apache.jmeter.protocol.http.sampler.HTTPSamplerProxy;
import org.apache.jmeter.save.SaveService;
import org.apache.jmeter.testelement.TestPlan;
import org.apache.jmeter.threads.ThreadGroup;
import org.apache.jmeter.util.JMeterUtils;
import org.apache.jorphan.collections.HashTree;
import org.apache.jorphan.collections.SearchByClass;

/**
 * Integration test for correlateiq-jmeter-plugin.jar against Apache JMeter 5.6.3 APIs.
 */
public final class CorrelateIQPluginTest {

    public static void main(String[] args) throws Exception {
        if (args.length < 4) {
            throw new IllegalArgumentException(
                    "Usage: CorrelateIQPluginTest <jmeterHome> <exePath> <fixtureDir> <outDir>");
        }
        File jmeterHome = new File(args[0]);
        File exePath = new File(args[1]);
        File fixtureDir = new File(args[2]);
        File outDir = new File(args[3]);

        // 1. Verify ServiceLoader discovery of MenuCreator inside JAR
        boolean foundCreator = false;
        for (MenuCreator mc : ServiceLoader.load(MenuCreator.class)) {
            if (mc instanceof CorrelateIQMenuCreator) {
                foundCreator = true;
                JMenuItem[] toolsItems = mc.getMenuItemsAtLocation(MENU_LOCATION.TOOLS);
                assertTrue(toolsItems != null && toolsItems.length == 1,
                        "Expected 1 menu item in TOOLS location");
                assertTrue("CorrelateIQ Auto-Correlate...".equals(toolsItems[0].getText()),
                        "Unexpected menu item label: " + toolsItems[0].getText());
                assertTrue(mc.getMenuItemsAtLocation(MENU_LOCATION.FILE).length == 0,
                        "Expected 0 menu items in FILE location");
                assertTrue(mc.getTopLevelMenus().length == 0,
                        "Expected 0 top-level menus");
            }
        }
        assertTrue(foundCreator, "CorrelateIQMenuCreator not discovered via ServiceLoader!");
        System.out.println("[PASS] ServiceLoader + MenuCreator discovery verified.");

        // 2. Write a non-correlated recorded JMX alongside Run 1 / Run 2 fixtures and execute CLI via plugin runner
        File recordedJmx = new File(outDir.getParentFile(), "recorded_open.jmx");
        String recordedXml = "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n"
                + "<jmeterTestPlan version=\"1.2\" properties=\"5.0\" jmeter=\"5.6.3\">\n"
                + "  <hashTree>\n"
                + "    <TestPlan testname=\"Open Plan\" enabled=\"true\"/>\n"
                + "    <hashTree>\n"
                + "      <ThreadGroup testname=\"Thread Group\" enabled=\"true\"/>\n"
                + "      <hashTree>\n"
                + "        <TransactionController testname=\"T01_OpenLogin\" enabled=\"true\"/>\n"
                + "        <hashTree>\n"
                + "          <HTTPSamplerProxy testname=\"login_get\" enabled=\"true\">\n"
                + "            <stringProp name=\"HTTPSampler.method\">GET</stringProp>\n"
                + "            <stringProp name=\"HTTPSampler.path\">/login</stringProp>\n"
                + "          </HTTPSamplerProxy>\n"
                + "          <hashTree/>\n"
                + "        </hashTree>\n"
                + "        <TransactionController testname=\"T02_SignIn\" enabled=\"true\"/>\n"
                + "        <hashTree>\n"
                + "          <HTTPSamplerProxy testname=\"login_post\" enabled=\"true\">\n"
                + "            <stringProp name=\"HTTPSampler.method\">POST</stringProp>\n"
                + "            <stringProp name=\"HTTPSampler.path\">/login</stringProp>\n"
                + "          </HTTPSamplerProxy>\n"
                + "          <hashTree/>\n"
                + "        </hashTree>\n"
                + "        <TransactionController testname=\"T03_OrderFlow\" enabled=\"true\"/>\n"
                + "        <hashTree>\n"
                + "          <HTTPSamplerProxy testname=\"create_order\" enabled=\"true\">\n"
                + "            <stringProp name=\"HTTPSampler.method\">POST</stringProp>\n"
                + "            <stringProp name=\"HTTPSampler.path\">/api/order</stringProp>\n"
                + "          </HTTPSamplerProxy>\n"
                + "          <hashTree/>\n"
                + "          <HTTPSamplerProxy testname=\"view_order\" enabled=\"true\">\n"
                + "            <stringProp name=\"HTTPSampler.method\">GET</stringProp>\n"
                + "            <stringProp name=\"HTTPSampler.path\">/api/order/999</stringProp>\n"
                + "          </HTTPSamplerProxy>\n"
                + "          <hashTree/>\n"
                + "        </hashTree>\n"
                + "      </hashTree>\n"
                + "    </hashTree>\n"
                + "  </hashTree>\n"
                + "</jmeterTestPlan>\n";
        Files.write(recordedJmx.toPath(), recordedXml.getBytes(StandardCharsets.UTF_8));

        File run1 = new File(fixtureDir, "run1.xml");
        File run2 = new File(fixtureDir, "run2.xml");
        File inputs = new File(fixtureDir, "inputs.csv");

        RequestSpec spec = new RequestSpec(
                exePath, run1, run2, recordedJmx, inputs, outDir, "csv");
        final List<String> captured = new ArrayList<String>();
        RunResult res = CorrelateIQRunner.execute(spec, new java.util.function.Consumer<String>() {
            @Override
            public void accept(String line) {
                captured.add(line);
            }
        });
        assertTrue(res.exitCode == 0, "Expected exitCode 0, got " + res.exitCode);
        assertTrue(res.finalJmx.isFile(), "final.jmx missing: " + res.finalJmx);
        assertTrue(res.usersCsv.isFile(), "users.csv missing: " + res.usersCsv);
        assertTrue(new File(outDir, "log/run1.xml").isFile(), "log/run1.xml missing");
        assertTrue(new File(outDir, "log/run2.xml").isFile(), "log/run2.xml missing");
        assertTrue(new File(outDir, "recorded script/recorded.jmx").isFile(),
                "recorded script/recorded.jmx missing");
        System.out.println("[PASS] CorrelateIQRunner executed cleanly (" + captured.size() + " log lines).");

        // 3. Load generated final.jmx using JMeter's real SaveService.loadTree!
        JMeterUtils.setJMeterHome(jmeterHome.getAbsolutePath());
        JMeterUtils.loadJMeterProperties(
                new File(new File(jmeterHome, "bin"), "jmeter.properties").getAbsolutePath());
        JMeterUtils.initLocale();
        SaveService.loadProperties();

        HashTree tree = SaveService.loadTree(res.finalJmx);
        assertTrue(tree != null && !tree.isEmpty(), "SaveService.loadTree returned empty tree");

        List<String> txNames = new ArrayList<String>();
        SearchByClass<TransactionController> txSearch =
                new SearchByClass<TransactionController>(TransactionController.class);
        tree.traverse(txSearch);
        for (TransactionController tc : txSearch.getSearchResults()) {
            txNames.add(tc.getName());
        }
        assertTrue(txNames.size() == 3, "Expected 3 TransactionControllers, found " + txNames);
        assertTrue(txNames.contains("T01_OpenLogin"), "Missing T01_OpenLogin");
        assertTrue(txNames.contains("T02_SignIn"), "Missing T02_SignIn");
        assertTrue(txNames.contains("T03_OrderFlow"), "Missing T03_OrderFlow");

        assertCount(tree, ThreadGroup.class, 1, "ThreadGroup");
        assertCount(tree, CSVDataSet.class, 1, "CSVDataSet");
        assertCount(tree, CookieManager.class, 1, "CookieManager");
        assertCount(tree, CacheManager.class, 1, "CacheManager");
        assertCount(tree, HTTPSamplerProxy.class, 4, "HTTPSamplerProxy");
        assertCount(tree, RegexExtractor.class, 1, "RegexExtractor");
        assertCount(tree, JSONPostProcessor.class, 1, "JSONPostProcessor");

        // Verify SCR01 ThreadGroup, SCR01_thread/SCR01_iteration, dp_protocol/dp_host/dp_port,
        // dp_filepath BeanShell UDV, ${dp_filepath}/data/users.csv, SCR01_T01_R01_<path>,
        // and extractor TestPlan.comments with Match No. and Match Count.
        TestPlan tp = singleElement(tree, TestPlan.class, "TestPlan");
        Map<String, String> udvs = tp.getUserDefinedVariables();
        assertTrue("1".equals(udvs.get("SCR01_thread")),
                "Missing SCR01_thread UDV (found keys: " + udvs.keySet() + ")");
        assertTrue("1".equals(udvs.get("SCR01_iteration")),
                "Missing SCR01_iteration UDV (found keys: " + udvs.keySet() + ")");
        assertTrue("1".equals(udvs.get("dp_rampup")), "Missing dp_rampup UDV");
        assertTrue("http".equals(udvs.get("dp_protocol")),
                "Expected dp_protocol=http, got " + udvs.get("dp_protocol"));
        assertTrue("app.example.local".equals(udvs.get("dp_host")),
                "Expected dp_host=app.example.local, got " + udvs.get("dp_host"));
        assertTrue("8080".equals(udvs.get("dp_port")),
                "Expected dp_port=8080, got " + udvs.get("dp_port"));
        String expectedFilepath = "${__BeanShell(import org.apache.jmeter.services.FileServer; "
                + "FileServer.getFileServer().getBaseDir();)}";
        assertTrue(expectedFilepath.equals(udvs.get("dp_filepath")),
                "Unexpected dp_filepath UDV: " + udvs.get("dp_filepath"));

        SearchByClass<ConfigTestElement> cfgSearch =
                new SearchByClass<ConfigTestElement>(ConfigTestElement.class);
        tree.traverse(cfgSearch);
        ConfigTestElement reqDefaults = null;
        for (ConfigTestElement el : cfgSearch.getSearchResults()) {
            if ("HTTP Request Defaults".equals(el.getName())) {
                reqDefaults = el;
                break;
            }
        }
        assertTrue(reqDefaults != null, "Missing HTTP Request Defaults ConfigTestElement");
        assertTrue("${dp_host}".equals(reqDefaults.getPropertyAsString("HTTPSampler.domain")),
                "Expected ${dp_host} in HTTP Request Defaults");
        assertTrue("${dp_port}".equals(reqDefaults.getPropertyAsString("HTTPSampler.port")),
                "Expected ${dp_port} in HTTP Request Defaults");
        assertTrue("${dp_protocol}".equals(reqDefaults.getPropertyAsString("HTTPSampler.protocol")),
                "Expected ${dp_protocol} in HTTP Request Defaults");

        ThreadGroup tg = singleElement(tree, ThreadGroup.class, "ThreadGroup");
        assertTrue("SCR01".equals(tg.getName()), "Expected ThreadGroup SCR01, got " + tg.getName());
        assertTrue("${SCR01_thread}".equals(tg.getPropertyAsString("ThreadGroup.num_threads")),
                "Unexpected num_threads: " + tg.getPropertyAsString("ThreadGroup.num_threads"));
        assertTrue("${dp_rampup}".equals(tg.getPropertyAsString("ThreadGroup.ramp_time")),
                "Unexpected ramp_time: " + tg.getPropertyAsString("ThreadGroup.ramp_time"));
        assertTrue("${SCR01_iteration}".equals(
                tg.getSamplerController().getPropertyAsString("LoopController.loops")),
                "Unexpected LoopController.loops");

        CSVDataSet csv = singleElement(tree, CSVDataSet.class, "CSVDataSet");
        assertTrue("${dp_filepath}/data/users.csv".equals(csv.getPropertyAsString("filename")),
                "Unexpected CSVDataSet filename: " + csv.getPropertyAsString("filename"));
        assertTrue("dp_username".equals(csv.getPropertyAsString("variableNames")),
                "Unexpected CSVDataSet variableNames: " + csv.getPropertyAsString("variableNames"));

        RegexExtractor rx = singleElement(tree, RegexExtractor.class, "RegexExtractor");
        assertTrue("dc_csrf_token".equals(rx.getRefName()),
                "Expected dc_csrf_token, got " + rx.getRefName());
        String rxComment = rx.getComment();
        assertTrue(rxComment != null && rxComment.contains("Match No.: 1")
                && rxComment.contains("Match Count: 1"),
                "Expected Match No. and Match Count comment on RegexExtractor, got: " + rxComment);
        JSONPostProcessor jx = singleElement(tree, JSONPostProcessor.class, "JSONPostProcessor");
        assertTrue("dc_order_id".equals(jx.getRefNames()),
                "Expected dc_order_id, got " + jx.getRefNames());
        String jxComment = jx.getComment();
        assertTrue(jxComment != null && jxComment.contains("Match Count: 1"),
                "Expected Match Count comment on JSONPostProcessor, got: " + jxComment);

        SearchByClass<HTTPSamplerProxy> samplerSearch =
                new SearchByClass<HTTPSamplerProxy>(HTTPSamplerProxy.class);
        tree.traverse(samplerSearch);
        List<String> samplerNames = new ArrayList<String>();
        for (HTTPSamplerProxy s : samplerSearch.getSearchResults()) {
            samplerNames.add(s.getName());
        }
        assertTrue(samplerNames.contains("SCR01_T01_R01_login"),
                "Missing SCR01_T01_R01_login in " + samplerNames);
        assertTrue(samplerNames.contains("SCR01_T03_R01_api/order"),
                "Missing SCR01_T03_R01_api/order in " + samplerNames);

        SearchByClass<ResponseAssertion> raSearch =
                new SearchByClass<ResponseAssertion>(ResponseAssertion.class);
        tree.traverse(raSearch);
        Collection<ResponseAssertion> assertions = raSearch.getSearchResults();
        assertTrue(!assertions.isEmpty(), "Expected ResponseAssertions in generated JMX");
        for (ResponseAssertion ra : assertions) {
            assertTrue(!"Assertion.response_code".equals(ra.getTestField()),
                    "Status code assertions must not be generated");
            String msg = ra.getCustomFailureMessage();
            assertTrue(msg != null && msg.startsWith("Expected to contain \""),
                    "Missing Expected to contain prefix in custom_message: " + msg);
            assertTrue(msg.contains("|| ${dp_username} || ${__threadGroupName()} || ${__samplerName()} || ${__BeanShell(vars.getIteration();,)}"),
                    "Unexpected custom assertion failure message (with dp_username): " + msg);
        }

        // 4. Verify custom CSV filename ("data/user.csv") and custom Thread Group ("SCR02")
        File customOut = new File(outDir.getParentFile(), "out_custom");
        RequestSpec customSpec = new RequestSpec(
                exePath, run1, run2, recordedJmx, inputs, customOut, "csv",
                "data/user.csv", "SCR02");
        RunResult customRes = CorrelateIQRunner.execute(customSpec, null);
        assertTrue(customRes.exitCode == 0, "Expected custom run exitCode 0");
        assertTrue(customRes.usersCsv.isFile() && "user.csv".equals(customRes.usersCsv.getName()),
                "Expected custom data/user.csv, got " + customRes.usersCsv);
        HashTree customTree = SaveService.loadTree(customRes.finalJmx);
        ThreadGroup customTg = singleElement(customTree, ThreadGroup.class, "ThreadGroup");
        assertTrue("SCR02".equals(customTg.getName()), "Expected SCR02, got " + customTg.getName());
        TestPlan customTp = singleElement(customTree, TestPlan.class, "TestPlan");
        assertTrue("1".equals(customTp.getUserDefinedVariables().get("SCR02_thread")),
                "Expected SCR02_thread UDV");
        assertTrue("${SCR02_thread}".equals(
                customTg.getPropertyAsString("ThreadGroup.num_threads")),
                "Expected ${SCR02_thread}");
        CSVDataSet customCsv = singleElement(customTree, CSVDataSet.class, "CSVDataSet");
        assertTrue("${dp_filepath}/data/user.csv".equals(customCsv.getPropertyAsString("filename")),
                "Unexpected custom CSVDataSet filename: "
                        + customCsv.getPropertyAsString("filename"));
        System.out.println("[PASS] JMeter 5.6.3 SaveService.loadTree verified all elements, conventions, and custom CSV path!");

        // 5. Verify same-value / single-run daily token detection via plugin JAR runner
        File sameDayRun1 = new File(outDir.getParentFile(), "same_day_run1.xml");
        String sameDayXml = "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n"
                + "<testResults version=\"1.2\">\n"
                + "  <httpSample t=\"50\" lt=\"40\" ts=\"1700000000000\" s=\"true\" lb=\"/login\" rc=\"200\" rm=\"OK\">\n"
                + "    <responseHeader class=\"java.lang.String\">HTTP/1.1 200 OK\nContent-Type: text/html\n</responseHeader>\n"
                + "    <requestHeader class=\"java.lang.String\">Host: app.example.local\n</requestHeader>\n"
                + "    <responseData class=\"java.lang.String\">&lt;html&gt;&lt;form&gt;&lt;input type=&quot;hidden&quot; name=&quot;csrf&quot; value=&quot;DAILY_CSRF_91&quot;/&gt;&lt;/form&gt;&lt;/html&gt;</responseData>\n"
                + "    <method class=\"java.lang.String\">GET</method>\n"
                + "    <queryString class=\"java.lang.String\"></queryString>\n"
                + "    <samplerData class=\"java.lang.String\"></samplerData>\n"
                + "    <java.net.URL>http://app.example.local/login</java.net.URL>\n"
                + "  </httpSample>\n"
                + "  <httpSample t=\"60\" lt=\"50\" ts=\"1700000001000\" s=\"true\" lb=\"/login\" rc=\"200\" rm=\"OK\">\n"
                + "    <responseHeader class=\"java.lang.String\">HTTP/1.1 200 OK\nContent-Type: application/json\n</responseHeader>\n"
                + "    <requestHeader class=\"java.lang.String\">Host: app.example.local\nContent-Type: application/x-www-form-urlencoded\n</requestHeader>\n"
                + "    <responseData class=\"java.lang.String\">{&quot;access_token&quot;:&quot;DAILY_JWT_8899&quot;}</responseData>\n"
                + "    <method class=\"java.lang.String\">POST</method>\n"
                + "    <queryString class=\"java.lang.String\">user=alice&amp;csrf=DAILY_CSRF_91</queryString>\n"
                + "    <samplerData class=\"java.lang.String\"></samplerData>\n"
                + "    <java.net.URL>http://app.example.local/login</java.net.URL>\n"
                + "  </httpSample>\n"
                + "  <httpSample t=\"55\" lt=\"45\" ts=\"1700000005000\" s=\"true\" lb=\"/api/order\" rc=\"201\" rm=\"Created\">\n"
                + "    <responseHeader class=\"java.lang.String\">HTTP/1.1 201 Created\nContent-Type: application/json\n</responseHeader>\n"
                + "    <requestHeader class=\"java.lang.String\">Host: app.example.local\nAuthorization: Bearer DAILY_JWT_8899\nContent-Type: application/json\n</requestHeader>\n"
                + "    <responseData class=\"java.lang.String\">{&quot;orderId&quot;:501}</responseData>\n"
                + "    <method class=\"java.lang.String\">POST</method>\n"
                + "    <queryString class=\"java.lang.String\">{&quot;item&quot;:&quot;widget-pro&quot;}</queryString>\n"
                + "    <samplerData class=\"java.lang.String\"></samplerData>\n"
                + "    <java.net.URL>http://app.example.local/api/order</java.net.URL>\n"
                + "  </httpSample>\n"
                + "  <httpSample t=\"30\" lt=\"25\" ts=\"1700000005500\" s=\"true\" lb=\"/api/order/501\" rc=\"200\" rm=\"OK\">\n"
                + "    <responseHeader class=\"java.lang.String\">HTTP/1.1 200 OK\nContent-Type: application/json\n</responseHeader>\n"
                + "    <requestHeader class=\"java.lang.String\">Host: app.example.local\nAuthorization: Bearer DAILY_JWT_8899\n</requestHeader>\n"
                + "    <responseData class=\"java.lang.String\">{&quot;orderId&quot;:501,&quot;status&quot;:&quot;ok&quot;}</responseData>\n"
                + "    <method class=\"java.lang.String\">GET</method>\n"
                + "    <queryString class=\"java.lang.String\"></queryString>\n"
                + "    <samplerData class=\"java.lang.String\"></samplerData>\n"
                + "    <java.net.URL>http://app.example.local/api/order/501?_dc=1796021341508</java.net.URL>\n"
                + "  </httpSample>\n"
                + "  <httpSample t=\"10\" lt=\"8\" ts=\"1700000005600\" s=\"true\" lb=\"/static/app.js\" rc=\"200\" rm=\"OK\">\n"
                + "    <responseHeader class=\"java.lang.String\">HTTP/1.1 200 OK\nContent-Type: text/plain\n</responseHeader>\n"
                + "    <requestHeader class=\"java.lang.String\">Host: app.example.local\n</requestHeader>\n"
                + "    <responseData class=\"java.lang.String\">console.log(1)</responseData>\n"
                + "    <method class=\"java.lang.String\">GET</method>\n"
                + "    <queryString class=\"java.lang.String\"></queryString>\n"
                + "    <samplerData class=\"java.lang.String\"></samplerData>\n"
                + "    <java.net.URL>http://app.example.local/static/app.js;jsessionid=abc</java.net.URL>\n"
                + "  </httpSample>\n"
                + "</testResults>\n";
        Files.write(sameDayRun1.toPath(), sameDayXml.getBytes(StandardCharsets.UTF_8));
        File sameDayOut = new File(outDir.getParentFile(), "out_same_day");
        RequestSpec sameDaySpec = new RequestSpec(
                exePath, sameDayRun1, null, null, null, sameDayOut, "csv",
                "data/users.csv", "SCR01", true,
                ".*app\\.example\\.local.*", "", "OPTIONS");

        // Verify inspect-filters runner executes cleanly on XML files
        List<String> inspectLines = CorrelateIQRunner.inspectFilters(sameDaySpec, null);
        assertTrue(!inspectLines.isEmpty(), "Expected inspectFilters output lines");
        boolean sawAppHost = false;
        for (String line : inspectLines) {
            if (line.contains("app.example.local")) {
                sawAppHost = true;
                break;
            }
        }
        assertTrue(sawAppHost, "Expected app.example.local in inspectFilters: " + inspectLines);

        RunResult sameDayRes = CorrelateIQRunner.execute(sameDaySpec, null);
        assertTrue(sameDayRes.exitCode == 0, "Expected same-day run exitCode 0");
        String sameDayJmx = new String(
                Files.readAllBytes(sameDayRes.finalJmx.toPath()), StandardCharsets.UTF_8);
        assertTrue(!sameDayJmx.contains("DAILY_CSRF_91"), "Unreplaced DAILY_CSRF_91 in same-day JMX");
        assertTrue(!sameDayJmx.contains("DAILY_JWT_8899"), "Unreplaced DAILY_JWT_8899 in same-day JMX");
        assertTrue(!sameDayJmx.contains("1796021341508"), "Unreplaced 1796021341508 in same-day JMX");
        assertTrue(!sameDayJmx.contains("app.js"), "Matrix static .js was not filtered!");
        assertTrue(sameDayJmx.contains("${__time(,)}"), "Missing ${__time(,)} for epoch timestamp");
        assertTrue(sameDayJmx.contains("${dc_csrf_token}"), "Missing ${dc_csrf_token}");
        assertTrue(sameDayJmx.contains("${dc_access_token}"), "Missing ${dc_access_token}");
        assertTrue(sameDayJmx.contains("${dc_order_id}"), "Missing ${dc_order_id}");
        HashTree sameDayTree = SaveService.loadTree(sameDayRes.finalJmx);
        assertCount(sameDayTree, RegexExtractor.class, 1, "Same-day RegexExtractor");
        assertCount(sameDayTree, JSONPostProcessor.class, 2, "Same-day JSONPostProcessor");
        SearchByClass<ResponseAssertion> sameDayRaSearch =
                new SearchByClass<ResponseAssertion>(ResponseAssertion.class);
        sameDayTree.traverse(sameDayRaSearch);
        Collection<ResponseAssertion> sameDayAssertions = sameDayRaSearch.getSearchResults();
        assertTrue(!sameDayAssertions.isEmpty(), "Expected ResponseAssertions in same-day JMX");
        for (ResponseAssertion ra : sameDayAssertions) {
            assertTrue(!"Assertion.response_code".equals(ra.getTestField()),
                    "Status code assertions must not be generated in same-day JMX");
            String msg = ra.getCustomFailureMessage();
            assertTrue(msg != null && msg.startsWith("Expected to contain \""),
                    "Missing Expected to contain prefix in same-day custom_message: " + msg);
            assertTrue(!msg.contains("${dp_username}"),
                    "Unexpected dp_username when no username parameter exists: " + msg);
            assertTrue(msg.endsWith("|| ${__threadGroupName()} || ${__samplerName()} || ${__BeanShell(vars.getIteration();,)}"),
                    "Unexpected same-day custom assertion failure message: " + msg);
        }
        System.out.println("[PASS] Same-day / single-run daily token correlation and custom assertion messages verified in JMeter JAR!");

        // 6. Verify built-in Start/Stop Server lifecycle from CorrelateIQRunner on test port 18765
        int testPort = 18765;
        assertTrue(!CorrelateIQRunner.isServerReachable("127.0.0.1", testPort),
                "Test port " + testPort + " unexpectedly occupied before start");
        List<String> serverLogs = new ArrayList<String>();
        try {
            boolean started = CorrelateIQRunner.startServer(
                    exePath, "127.0.0.1", testPort, serverLogs::add);
            assertTrue(started, "Expected CorrelateIQRunner.startServer to return true");
            assertTrue(CorrelateIQRunner.isManagedServerRunning(),
                    "Expected managed server process to be alive");
            assertTrue(CorrelateIQRunner.isServerReachable("127.0.0.1", testPort),
                    "Expected server health endpoint to be reachable on port " + testPort);
        } finally {
            CorrelateIQRunner.stopServer();
        }
        Thread.sleep(400L);
        assertTrue(!CorrelateIQRunner.isManagedServerRunning(),
                "Expected managed server process to stop");
        assertTrue(!CorrelateIQRunner.isServerReachable("127.0.0.1", testPort),
                "Expected port " + testPort + " to close after stopServer()");
        System.out.println("[PASS] CorrelateIQRunner startServer / health check / stopServer verified!");

        // 7. Verify nested Downloads/CorrAI2-protable/CorrAI2-protable/.venv auto-discovery
        File fakeDownloads = new File(outDir.getParentFile(), "fake_downloads");
        File fakeOuter = new File(fakeDownloads, "CorrAI2-protable");
        File fakeNested = new File(fakeOuter, "CorrAI2-protable");
        File fakeVenv = new File(fakeNested, ".venv");
        File fakeScripts = new File(fakeVenv, "Scripts");
        assertTrue(fakeScripts.mkdirs() || fakeScripts.isDirectory(), "Failed creating fake Scripts dir");
        File fakeExe = new File(fakeScripts, "correlateiq.exe");
        Files.write(fakeExe.toPath(), "stub".getBytes(StandardCharsets.UTF_8));
        File discovered = CorrelateIQRunner.scanFolderForCorrelateIq(fakeDownloads);
        assertTrue(fakeExe.equals(discovered),
                "Expected scanFolderForCorrelateIq to find nested " + fakeExe + ", got " + discovered);
        assertTrue(fakeExe.equals(CorrelateIQRunner.resolveExecutableFromInput(fakeVenv)),
                "Expected resolveExecutableFromInput(.venv) to resolve correlateiq.exe");
        assertTrue(fakeExe.equals(CorrelateIQRunner.resolveExecutableFromInput(fakeNested)),
                "Expected resolveExecutableFromInput(projectDir) to resolve correlateiq.exe");
        System.out.println("[PASS] Nested Downloads/Desktop CorrelateIQ CLI auto-discovery verified!");
    }

    private static <T> T singleElement(HashTree tree, Class<T> cls, String label) {
        SearchByClass<T> search = new SearchByClass<T>(cls);
        tree.traverse(search);
        Collection<T> found = search.getSearchResults();
        assertTrue(found.size() == 1, "Expected 1 " + label + ", found " + found.size());
        return found.iterator().next();
    }

    private static <T> void assertCount(
            HashTree tree, Class<T> cls, int expected, String label) {
        SearchByClass<T> search = new SearchByClass<T>(cls);
        tree.traverse(search);
        Collection<T> found = search.getSearchResults();
        assertTrue(found.size() == expected,
                "Expected " + expected + " " + label + "(s), found " + found.size());
    }

    private static void assertTrue(boolean cond, String msg) {
        if (!cond) {
            throw new AssertionError(msg);
        }
    }
}
