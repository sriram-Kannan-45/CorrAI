package com.corrai.realtime.jmeter;

import com.corrai.realtime.jmeter.LiveModels.CorrelationSummary;
import com.corrai.realtime.jmeter.LiveModels.ParameterSpec;
import com.corrai.realtime.jmeter.LiveModels.RealtimeFilterConfig;
import java.awt.BorderLayout;
import java.awt.Color;
import java.awt.Cursor;
import java.awt.Dimension;
import java.awt.FlowLayout;
import java.awt.Font;
import java.awt.GraphicsEnvironment;
import java.awt.GridBagConstraints;
import java.awt.GridBagLayout;
import java.awt.Insets;
import java.awt.Rectangle;
import java.awt.Window;
import java.io.File;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import javax.swing.BorderFactory;
import javax.swing.Box;
import javax.swing.BoxLayout;
import javax.swing.JButton;
import javax.swing.JCheckBox;
import javax.swing.JComboBox;
import javax.swing.JDialog;
import javax.swing.JFileChooser;
import javax.swing.JLabel;
import javax.swing.JOptionPane;
import javax.swing.JPanel;
import javax.swing.JScrollPane;
import javax.swing.JSpinner;
import javax.swing.JSplitPane;
import javax.swing.JTabbedPane;
import javax.swing.JTable;
import javax.swing.JTextArea;
import javax.swing.JTextField;
import javax.swing.JToggleButton;
import javax.swing.ListSelectionModel;
import javax.swing.SpinnerNumberModel;
import javax.swing.SwingUtilities;
import javax.swing.SwingWorker;
import javax.swing.table.AbstractTableModel;

/**
 * Modeless live dashboard for one-click JMeter HTTP(S) recording with real-time CorrAI
 * dynamic value detection and auto-correlation.
 */
public final class CorrAILiveDialog extends JDialog
        implements RealTimeCorrelationController.Listener {

    private static final long serialVersionUID = 1L;
    private static CorrAILiveDialog instance;

    private final transient RealTimeCorrelationController controller =
            RealTimeCorrelationController.getInstance();

    private final JButton startButton = new JButton("\u25B6 Start");
    private final JButton stopButton = new JButton("\u25A0 Stop");
    private final JSpinner portSpinner =
            new JSpinner(new SpinnerNumberModel(8888, 1024, 65535, 1));
    private final JLabel statusBadge =
            new JLabel("Auto-Armed \u2014 Start JMeter's HTTP(S) Recorder normally (or click Start)");
    private final JLabel countersLabel =
            new JLabel("Kept: 0  |  Filtered: 0  |  Dynamic (dc_*): 0  |  Parameterized (dp_*): 0");
    private final JCheckBox autoArmCheck =
            new JCheckBox("Auto-correlate when JMeter Recorder starts", true);
    private final JToggleButton settingsToggle = new JToggleButton("\u2699 Settings");

    private final JPanel settingsPanel = new JPanel(new GridBagLayout());
    private final JTextField exeField = new JTextField(30);
    private final JTextField includeHostsField = new JTextField(18);
    private final JTextField excludeHostsField = new JTextField(18);
    private final JTextField scriptPrefixField = new JTextField("SCR01", 8);
    private final JTextField txPatternField = new JTextField("{tg}_T{nn}", 14);
    private final JTextField samplerPatternField = new JTextField("{tg}_T{nn}_R{seq}", 18);
    private final JComboBox<String> paramModeCombo =
            new JComboBox<>(new String[] {"csv", "udv"});
    private final JCheckBox autoParamCheck =
            new JCheckBox("Auto-parameterize (dp_*, Host Defaults, CSV)", true);
    private final JCheckBox autoNamingCheck =
            new JCheckBox("Auto-name ThreadGroup/Tx/Samplers (SCR01 / SCR01_T01_R01)", true);
    private final JCheckBox removeFilteredCheck =
            new JCheckBox("Remove filtered noise (.css/.js/3rd-party)", true);
    private final JCheckBox hideWhileRecordingCheck =
            new JCheckBox("Hide CorrAI window while recording", true);
    private final JCheckBox detectClientFnsCheck =
            new JCheckBox("Client functions (__UUID / __time)", true);
    private final JCheckBox preferCssBoundaryCheck =
            new JCheckBox("Prefer CSS / Boundary", true);
    private final JCheckBox correlateCookiesCheck =
            new JCheckBox("Correlate Cookies", true);

    private final CorrelationTableModel tableModel = new CorrelationTableModel();
    private final JTable table = new JTable(tableModel);
    private final ParameterTableModel paramTableModel = new ParameterTableModel();
    private final JTable paramTable = new JTable(paramTableModel);
    private final JTextArea logArea = new JTextArea(7, 60);

    private final JButton revertButton = new JButton("Revert Selected");
    private final JButton exportButton = new JButton("Export Report...");
    private final JButton clearButton = new JButton("Clear");

    private volatile boolean starting = false;
    private boolean wasRecordingActive = false;

    public static void showSingleton(Window owner) {
        SwingUtilities.invokeLater(
                () -> {
                    if (instance == null || !instance.isDisplayable()) {
                        instance = new CorrAILiveDialog(owner);
                    }
                    instance.wasRecordingActive =
                            RealTimeCorrelationController.getInstance().isRecordingActive();
                    if (!RealTimeCorrelationController.getInstance().isRecordingActive()) {
                        instance.portSpinner.setValue(
                                RealTimeCorrelationController.getInstance()
                                        .resolveConfiguredProxyPort());
                    }
                    if (RealTimeCorrelationController.getInstance().isAutoEnabled()
                            && org.apache.jmeter.gui.GuiPackage.getInstance() != null) {
                        RealTimeCorrelationController.getInstance()
                                .attachListenerToExistingRecorders(
                                        org.apache.jmeter.gui.GuiPackage.getInstance()
                                                .getTreeModel());
                    }
                    instance.syncFromController();
                    instance.setVisible(true);
                    instance.toFront();
                    instance.requestFocus();
                });
    }

    private CorrAILiveDialog(Window owner) {
        super(owner, "CorrAI \u2014 Real-Time Auto-Correlation", ModalityType.MODELESS);
        setDefaultCloseOperation(JDialog.HIDE_ON_CLOSE);
        initComponents();
        applyComfortableSize();
        setLocationRelativeTo(owner);
        controller.addListener(this);
        syncFromController();
    }

    private void initComponents() {
        JPanel root = new JPanel(new BorderLayout(8, 8));
        root.setBorder(BorderFactory.createEmptyBorder(10, 10, 10, 10));

        // Top section: One-click Start/Stop bar + collapsible Settings
        JPanel topContainer = new JPanel();
        topContainer.setLayout(new BoxLayout(topContainer, BoxLayout.Y_AXIS));

        JPanel heroBar = new JPanel(new BorderLayout(10, 6));
        heroBar.setBorder(
                BorderFactory.createCompoundBorder(
                        BorderFactory.createTitledBorder("Live Recording & Auto-Correlation"),
                        BorderFactory.createEmptyBorder(6, 8, 6, 8)));

        JPanel leftControls = new JPanel(new FlowLayout(FlowLayout.LEFT, 8, 2));
        startButton.setBackground(new Color(28, 132, 73));
        startButton.setForeground(Color.WHITE);
        startButton.setFocusPainted(false);
        startButton.setFont(startButton.getFont().deriveFont(Font.BOLD, 13f));
        startButton.addActionListener(e -> onStartClicked());

        stopButton.setBackground(new Color(180, 48, 48));
        stopButton.setForeground(Color.WHITE);
        stopButton.setFocusPainted(false);
        stopButton.setFont(stopButton.getFont().deriveFont(Font.BOLD, 13f));
        stopButton.addActionListener(e -> onStopClicked());

        portSpinner.setPreferredSize(new Dimension(78, 26));
        leftControls.add(startButton);
        leftControls.add(stopButton);
        leftControls.add(Box.createHorizontalStrut(6));
        leftControls.add(new JLabel("Proxy Port:"));
        leftControls.add(portSpinner);
        leftControls.add(Box.createHorizontalStrut(8));
        leftControls.add(statusBadge);

        JPanel rightControls = new JPanel(new FlowLayout(FlowLayout.RIGHT, 8, 2));
        autoArmCheck.addActionListener(
                e -> controller.setAutoEnabled(autoArmCheck.isSelected()));
        settingsToggle.addActionListener(
                e -> {
                    settingsPanel.setVisible(settingsToggle.isSelected());
                    revalidate();
                    repaint();
                });
        rightControls.add(autoArmCheck);
        rightControls.add(settingsToggle);

        JPanel statusStrip = new JPanel(new FlowLayout(FlowLayout.LEFT, 8, 0));
        countersLabel.setFont(countersLabel.getFont().deriveFont(Font.BOLD, 12f));
        statusStrip.add(countersLabel);

        heroBar.add(leftControls, BorderLayout.WEST);
        heroBar.add(rightControls, BorderLayout.EAST);
        heroBar.add(statusStrip, BorderLayout.SOUTH);
        topContainer.add(heroBar);

        buildSettingsPanel();
        settingsPanel.setVisible(false);
        topContainer.add(settingsPanel);

        root.add(topContainer, BorderLayout.NORTH);

        // Center split: Separate Dynamic Correlations & Parameterized Values tabs + Live Log
        table.setSelectionMode(ListSelectionModel.SINGLE_SELECTION);
        table.setAutoResizeMode(JTable.AUTO_RESIZE_LAST_COLUMN);
        table.setFillsViewportHeight(true);
        table.setRowHeight(22);

        JScrollPane tableScroll = new JScrollPane(table);

        paramTable.setSelectionMode(ListSelectionModel.SINGLE_SELECTION);
        paramTable.setAutoResizeMode(JTable.AUTO_RESIZE_LAST_COLUMN);
        paramTable.setFillsViewportHeight(true);
        paramTable.setRowHeight(22);
        JScrollPane paramScroll = new JScrollPane(paramTable);

        JTabbedPane detectionTabs = new JTabbedPane();
        detectionTabs.addTab("Dynamic Correlations (dc_*)", tableScroll);
        detectionTabs.addTab("Parameterized Values (dp_*)", paramScroll);

        logArea.setEditable(false);
        logArea.setFont(new Font(Font.MONOSPACED, Font.PLAIN, 12));
        JScrollPane logScroll = new JScrollPane(logArea);
        logScroll.setBorder(BorderFactory.createTitledBorder("Real-Time Activity Log"));

        JSplitPane splitPane = new JSplitPane(JSplitPane.VERTICAL_SPLIT, detectionTabs, logScroll);
        splitPane.setResizeWeight(0.66);
        splitPane.setDividerLocation(260);
        root.add(splitPane, BorderLayout.CENTER);

        // Bottom actions
        JPanel bottomBar = new JPanel(new BorderLayout());
        JPanel leftActions = new JPanel(new FlowLayout(FlowLayout.LEFT, 8, 2));
        revertButton.addActionListener(e -> onRevertSelected());
        exportButton.addActionListener(e -> onExportReport());
        clearButton.addActionListener(e -> controller.clearSessionData());
        leftActions.add(revertButton);
        leftActions.add(exportButton);
        leftActions.add(clearButton);

        JPanel rightActions = new JPanel(new FlowLayout(FlowLayout.RIGHT, 8, 2));
        JButton closeBtn = new JButton("Close");
        closeBtn.addActionListener(e -> setVisible(false));
        rightActions.add(closeBtn);

        bottomBar.add(leftActions, BorderLayout.WEST);
        bottomBar.add(rightActions, BorderLayout.EAST);
        root.add(bottomBar, BorderLayout.SOUTH);

        setContentPane(root);
    }

    private void buildSettingsPanel() {
        settingsPanel.setBorder(
                BorderFactory.createTitledBorder(
                        "Naming Convention, Parameterization & Filter Options (Auto-Saved)"));
        loadConfigIntoFields(controller.getFilterConfig());

        GridBagConstraints gbc = new GridBagConstraints();
        gbc.insets = new Insets(3, 6, 3, 6);
        gbc.anchor = GridBagConstraints.WEST;
        gbc.fill = GridBagConstraints.HORIZONTAL;

        File detected = CliLocator.findExecutable(controller.getExeOverride());
        if (detected != null) {
            exeField.setText(detected.getAbsolutePath());
        }

        JButton browseExe = new JButton("Browse...");
        browseExe.addActionListener(
                e -> {
                    JFileChooser fc = new JFileChooser();
                    fc.setDialogTitle("Select correlateiq.exe or python.exe");
                    if (fc.showOpenDialog(this) == JFileChooser.APPROVE_OPTION) {
                        File selected = fc.getSelectedFile();
                        exeField.setText(selected.getAbsolutePath());
                        controller.setExeOverride(selected);
                    }
                });

        // Row 0: CLI path
        gbc.gridx = 0;
        gbc.gridy = 0;
        gbc.weightx = 0;
        settingsPanel.add(new JLabel("CorrAI CLI:"), gbc);
        gbc.gridx = 1;
        gbc.gridwidth = 4;
        gbc.weightx = 1.0;
        settingsPanel.add(exeField, gbc);
        gbc.gridx = 5;
        gbc.gridwidth = 1;
        gbc.weightx = 0;
        settingsPanel.add(browseExe, gbc);

        // Row 1: Naming & Param mode
        gbc.gridx = 0;
        gbc.gridy = 1;
        gbc.weightx = 0;
        settingsPanel.add(new JLabel("Script Prefix:"), gbc);
        gbc.gridx = 1;
        gbc.weightx = 0.25;
        settingsPanel.add(scriptPrefixField, gbc);
        gbc.gridx = 2;
        gbc.weightx = 0;
        settingsPanel.add(new JLabel("Tx Pattern:"), gbc);
        gbc.gridx = 3;
        gbc.weightx = 0.35;
        settingsPanel.add(txPatternField, gbc);
        gbc.gridx = 4;
        gbc.weightx = 0;
        settingsPanel.add(new JLabel("Param Mode:"), gbc);
        gbc.gridx = 5;
        gbc.weightx = 0.2;
        settingsPanel.add(paramModeCombo, gbc);

        // Row 2: Sampler Pattern + Hosts
        gbc.gridx = 0;
        gbc.gridy = 2;
        gbc.weightx = 0;
        settingsPanel.add(new JLabel("Sampler Pattern:"), gbc);
        gbc.gridx = 1;
        gbc.gridwidth = 2;
        gbc.weightx = 0.5;
        settingsPanel.add(samplerPatternField, gbc);
        gbc.gridx = 3;
        gbc.gridwidth = 1;
        gbc.weightx = 0;
        settingsPanel.add(new JLabel("Include Hosts:"), gbc);
        gbc.gridx = 4;
        gbc.gridwidth = 2;
        gbc.weightx = 0.5;
        settingsPanel.add(includeHostsField, gbc);

        // Row 3: Exclude Hosts + Save Settings
        gbc.gridx = 0;
        gbc.gridy = 3;
        gbc.gridwidth = 1;
        gbc.weightx = 0;
        settingsPanel.add(new JLabel("Exclude Hosts:"), gbc);
        gbc.gridx = 1;
        gbc.gridwidth = 4;
        gbc.weightx = 1.0;
        settingsPanel.add(excludeHostsField, gbc);
        JButton saveSettingsBtn = new JButton("Save Settings");
        saveSettingsBtn.addActionListener(
                e -> {
                    RealtimeFilterConfig saved = buildConfigFromUi();
                    controller.setFilterConfig(saved);
                    JOptionPane.showMessageDialog(
                            this,
                            "Settings saved. They will also apply automatically whenever "
                                    + "JMeter's HTTP(S) Test Script Recorder starts.",
                            "CorrAI Settings Saved",
                            JOptionPane.INFORMATION_MESSAGE);
                });
        gbc.gridx = 5;
        gbc.gridwidth = 1;
        gbc.weightx = 0;
        settingsPanel.add(saveSettingsBtn, gbc);

        // Row 4: Toggles row 1
        JPanel checkRow1 = new JPanel(new FlowLayout(FlowLayout.LEFT, 10, 0));
        checkRow1.add(hideWhileRecordingCheck);
        checkRow1.add(autoNamingCheck);
        checkRow1.add(autoParamCheck);
        checkRow1.add(removeFilteredCheck);

        gbc.gridx = 0;
        gbc.gridy = 4;
        gbc.gridwidth = 6;
        settingsPanel.add(checkRow1, gbc);

        // Row 5: Toggles row 2
        JPanel checkRow2 = new JPanel(new FlowLayout(FlowLayout.LEFT, 10, 0));
        checkRow2.add(detectClientFnsCheck);
        checkRow2.add(preferCssBoundaryCheck);
        checkRow2.add(correlateCookiesCheck);

        gbc.gridx = 0;
        gbc.gridy = 5;
        gbc.gridwidth = 6;
        settingsPanel.add(checkRow2, gbc);
    }

    private void loadConfigIntoFields(RealtimeFilterConfig cfg) {
        if (cfg == null) {
            return;
        }
        includeHostsField.setText(cfg.includeHosts == null ? "" : cfg.includeHosts);
        excludeHostsField.setText(cfg.excludeHosts == null ? "" : cfg.excludeHosts);
        scriptPrefixField.setText(
                (cfg.scriptPrefix == null || cfg.scriptPrefix.isEmpty()) ? "SCR01" : cfg.scriptPrefix);
        txPatternField.setText(
                (cfg.transactionPattern == null || cfg.transactionPattern.isEmpty())
                        ? "{tg}_T{nn}"
                        : cfg.transactionPattern);
        samplerPatternField.setText(
                (cfg.samplerPattern == null || cfg.samplerPattern.isEmpty())
                        ? "{tg}_T{nn}_R{seq}"
                        : cfg.samplerPattern);
        paramModeCombo.setSelectedItem("udv".equalsIgnoreCase(cfg.paramMode) ? "udv" : "csv");
        autoParamCheck.setSelected(cfg.autoParameterize);
        autoNamingCheck.setSelected(cfg.autoNaming);
        removeFilteredCheck.setSelected(cfg.removeFilteredSamplers);
        hideWhileRecordingCheck.setSelected(cfg.hideWhileRecording);
        detectClientFnsCheck.setSelected(cfg.detectClientFunctions);
        preferCssBoundaryCheck.setSelected(cfg.preferCssAndBoundary);
        correlateCookiesCheck.setSelected(cfg.correlateCookies);
    }

    private RealtimeFilterConfig buildConfigFromUi() {
        RealtimeFilterConfig cfg = new RealtimeFilterConfig();
        cfg.includeHosts = includeHostsField.getText().trim();
        cfg.excludeHosts = excludeHostsField.getText().trim();
        cfg.scriptPrefix =
                scriptPrefixField.getText().trim().isEmpty()
                        ? "SCR01"
                        : scriptPrefixField.getText().trim();
        cfg.transactionPattern =
                txPatternField.getText().trim().isEmpty()
                        ? "{tg}_T{nn}"
                        : txPatternField.getText().trim();
        cfg.samplerPattern =
                samplerPatternField.getText().trim().isEmpty()
                        ? "{tg}_T{nn}_R{seq}"
                        : samplerPatternField.getText().trim();
        cfg.paramMode = String.valueOf(paramModeCombo.getSelectedItem());
        RealtimeFilterConfig existingCfg = controller.getFilterConfig();
        if (existingCfg != null && existingCfg.csvFilename != null && !existingCfg.csvFilename.isEmpty()) {
            cfg.csvFilename = existingCfg.csvFilename;
        }
        cfg.autoParameterize = autoParamCheck.isSelected();
        cfg.autoNaming = autoNamingCheck.isSelected();
        cfg.removeFilteredSamplers = removeFilteredCheck.isSelected();
        cfg.hideWhileRecording = hideWhileRecordingCheck.isSelected();
        cfg.detectClientFunctions = detectClientFnsCheck.isSelected();
        cfg.preferCssAndBoundary = preferCssBoundaryCheck.isSelected();
        cfg.correlateCookies = correlateCookiesCheck.isSelected();
        return cfg;
    }

    private void applyComfortableSize() {
        Rectangle bounds =
                GraphicsEnvironment.getLocalGraphicsEnvironment().getMaximumWindowBounds();
        int width = Math.min(980, (int) (bounds.width * 0.85));
        int height = Math.min(640, (int) (bounds.height * 0.85));
        setSize(Math.max(740, width), Math.max(480, height));
    }

    private void onStartClicked() {
        if (starting || controller.isRecordingActive()) {
            return;
        }
        starting = true;
        int port = ((Number) portSpinner.getValue()).intValue();
        String exeText = exeField.getText().trim();
        File exeFile = exeText.isEmpty() ? null : new File(exeText);

        RealtimeFilterConfig cfg = buildConfigFromUi();

        statusBadge.setText("Starting engine & proxy on :" + port + "...");
        statusBadge.setForeground(new Color(180, 110, 0));
        setCursor(Cursor.getPredefinedCursor(Cursor.WAIT_CURSOR));
        updateButtonStates();

        new SwingWorker<Void, Void>() {
            @Override
            protected Void doInBackground() throws Exception {
                controller.startRecordingOneClick(port, exeFile, cfg);
                return null;
            }

            @Override
            protected void done() {
                starting = false;
                setCursor(Cursor.getDefaultCursor());
                boolean ok = false;
                try {
                    get();
                    ok = true;
                } catch (Exception ex) {
                    Throwable cause = ex.getCause() != null ? ex.getCause() : ex;
                    JOptionPane.showMessageDialog(
                            CorrAILiveDialog.this,
                            "Could not start real-time recording:\n" + cause.getMessage(),
                            "CorrAI Real-Time Error",
                            JOptionPane.ERROR_MESSAGE);
                }
                syncFromController();
                if (ok && cfg.hideWhileRecording) {
                    setVisible(false);
                }
            }
        }.execute();
    }

    private void onStopClicked() {
        controller.stopRecordingOneClick();
        syncFromController();
    }

    private void onRevertSelected() {
        int row = table.getSelectedRow();
        if (row < 0) {
            JOptionPane.showMessageDialog(
                    this, "Select a correlation row first.", "Revert Correlation", JOptionPane.INFORMATION_MESSAGE);
            return;
        }
        CorrelationSummary corr = tableModel.getRow(row);
        if (corr != null) {
            controller.revertCorrelation(corr.id);
        }
    }

    private void onExportReport() {
        JFileChooser fc = new JFileChooser();
        fc.setFileSelectionMode(JFileChooser.DIRECTORIES_ONLY);
        fc.setDialogTitle("Select folder for CorrAI Real-Time Reports");
        if (fc.showSaveDialog(this) != JFileChooser.APPROVE_OPTION) {
            return;
        }
        File dir = fc.getSelectedFile();
        try {
            Map<String, String> paths = controller.exportReports(dir);
            JOptionPane.showMessageDialog(
                    this,
                    "Exported:\nHTML: "
                            + paths.getOrDefault("report_html", "")
                            + "\nCSV: "
                            + paths.getOrDefault("report_csv", ""),
                    "Reports Exported",
                    JOptionPane.INFORMATION_MESSAGE);
        } catch (Exception ex) {
            JOptionPane.showMessageDialog(
                    this,
                    "Export failed: " + ex.getMessage(),
                    "Export Error",
                    JOptionPane.ERROR_MESSAGE);
        }
    }

    private void syncFromController() {
        if (!SwingUtilities.isEventDispatchThread()) {
            SwingUtilities.invokeLater(this::syncFromController);
            return;
        }
        boolean active = controller.isRecordingActive();
        autoArmCheck.setSelected(controller.isAutoEnabled());
        List<CorrelationSummary> corrs = controller.getCorrelationsSnapshot();
        tableModel.setRows(corrs);

        List<ParameterSpec> params = controller.getParametersSnapshot();
        paramTableModel.setRows(params);
        int paramCount = params.size();
        countersLabel.setText(
                String.format(
                        "Kept: %d  |  Filtered: %d  |  Dynamic (dc_*): %d  |  Parameterized (dp_*): %d",
                        controller.getKeptCount(),
                        controller.getFilteredCount(),
                        corrs.size(),
                        paramCount));

        if (starting) {
            statusBadge.setText("Starting engine & proxy...");
            statusBadge.setForeground(new Color(180, 110, 0));
        } else if (active) {
            statusBadge.setText(
                    "\u25CF Recording & Correlating on port " + controller.getActiveProxyPort());
            statusBadge.setForeground(new Color(20, 130, 65));
            if (!wasRecordingActive
                    && controller.getFilterConfig().hideWhileRecording
                    && isVisible()) {
                setVisible(false);
            }
        } else if (corrs.isEmpty() && controller.getKeptCount() == 0) {
            statusBadge.setText(
                    "Auto-Armed \u2014 Start JMeter's HTTP(S) Recorder normally (or click Start)");
            statusBadge.setForeground(new Color(60, 70, 80));
        } else {
            statusBadge.setText(
                    "Stopped \u2014 " + corrs.size() + " correlation(s) applied to Test Plan");
            statusBadge.setForeground(new Color(40, 85, 140));
        }

        List<String> logs = controller.getLogsSnapshot();
        logArea.setText(String.join("\n", logs));
        if (!logs.isEmpty()) {
            logArea.setCaretPosition(logArea.getDocument().getLength());
        }
        wasRecordingActive = active;
        updateButtonStates();
    }

    private void updateButtonStates() {
        boolean active = controller.isRecordingActive();
        startButton.setEnabled(!active && !starting);
        portSpinner.setEnabled(!active && !starting);
        stopButton.setEnabled(active && !starting);
    }

    @Override
    public void onStateChanged() {
        SwingUtilities.invokeLater(this::syncFromController);
    }

    @Override
    public void onCorrelationUpdated(CorrelationSummary summary) {
        SwingUtilities.invokeLater(this::syncFromController);
    }

    @Override
    public void onLogMessage(String line) {
        SwingUtilities.invokeLater(
                () -> {
                    if (logArea.getDocument().getLength() > 0) {
                        logArea.append("\n");
                    }
                    logArea.append(line);
                    logArea.setCaretPosition(logArea.getDocument().getLength());
                });
    }

    @Override
    public void onError(String message, Throwable error) {
        onLogMessage("[ERROR] " + message);
    }

    private static final class CorrelationTableModel extends AbstractTableModel {
        private static final long serialVersionUID = 1L;
        private static final String[] COLUMNS = {
            "Var Name", "Extractor", "Expression / Boundary", "Source", "Sample Value", "Used In", "Conf"
        };
        private transient List<CorrelationSummary> rows = new ArrayList<>();

        public void setRows(List<CorrelationSummary> newRows) {
            this.rows = new ArrayList<>(newRows);
            fireTableDataChanged();
        }

        public CorrelationSummary getRow(int row) {
            if (row < 0 || row >= rows.size()) {
                return null;
            }
            return rows.get(row);
        }

        @Override
        public int getRowCount() {
            return rows.size();
        }

        @Override
        public int getColumnCount() {
            return COLUMNS.length;
        }

        @Override
        public String getColumnName(int column) {
            return COLUMNS[column];
        }

        @Override
        public Object getValueAt(int rowIndex, int columnIndex) {
            CorrelationSummary c = rows.get(rowIndex);
            switch (columnIndex) {
                case 0:
                    return "${" + c.varName + "}";
                case 1:
                    if ("function".equals(c.correlationType)) {
                        return "Client Function";
                    }
                    return c.extractorType != null ? c.extractorType : "-";
                case 2:
                    if ("BoundaryExtractor".equals(c.extractorType)) {
                        return c.leftBoundary + " ... " + c.rightBoundary;
                    }
                    if ("HtmlExtractor".equals(c.extractorType)) {
                        return c.expression
                                + (c.cssAttribute != null && !c.cssAttribute.isEmpty()
                                        ? " [@" + c.cssAttribute + "]"
                                        : " [text]");
                    }
                    return c.expression;
                case 3:
                    return (c.sourceRequestLabel != null && !c.sourceRequestLabel.isEmpty())
                            ? c.sourceRequestLabel
                            : "Client";
                case 4:
                    return c.sampleRun1;
                case 5:
                    return RealTimeCorrelationController.getInstance().formatUsedLabels(c);
                case 6:
                    return String.format("%.0f%%", c.confidence * 100.0);
                default:
                    return "";
            }
        }
    }

    private static final class ParameterTableModel extends AbstractTableModel {
        private static final long serialVersionUID = 1L;
        private static final String[] COLUMNS = {
            "Var Name", "Classification", "Sample Value", "Used In", "Detection Reason"
        };
        private transient List<ParameterSpec> rows = new ArrayList<>();

        public void setRows(List<ParameterSpec> newRows) {
            this.rows = new ArrayList<>(newRows);
            fireTableDataChanged();
        }

        @Override
        public int getRowCount() {
            return rows.size();
        }

        @Override
        public int getColumnCount() {
            return COLUMNS.length;
        }

        @Override
        public String getColumnName(int column) {
            return COLUMNS[column];
        }

        @Override
        public Object getValueAt(int rowIndex, int columnIndex) {
            ParameterSpec p = rows.get(rowIndex);
            switch (columnIndex) {
                case 0:
                    return "${" + p.field + "}";
                case 1:
                    return "Parameterized";
                case 2:
                    return p.run1Value;
                case 3:
                    if (p.usedInRequests == null || p.usedInRequests.isEmpty()) {
                        return "-";
                    }
                    List<String> parts = new ArrayList<>();
                    for (Integer idx : p.usedInRequests) {
                        if (idx != null) {
                            parts.add("#" + idx);
                        }
                    }
                    return String.join(", ", parts);
                case 4:
                    return p.reason;
                default:
                    return "";
            }
        }
    }
}
