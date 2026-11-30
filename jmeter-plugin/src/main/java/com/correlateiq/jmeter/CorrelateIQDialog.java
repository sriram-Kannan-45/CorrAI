package com.correlateiq.jmeter;

import com.correlateiq.jmeter.CorrelateIQRunner.RequestSpec;
import com.correlateiq.jmeter.CorrelateIQRunner.RunResult;
import java.awt.BorderLayout;
import java.awt.Desktop;
import java.awt.FlowLayout;
import java.awt.Font;
import java.awt.Frame;
import java.awt.GridBagConstraints;
import java.awt.GridBagLayout;
import java.awt.Insets;
import java.awt.event.ActionEvent;
import java.awt.event.ActionListener;
import java.io.File;
import java.io.FileOutputStream;
import java.net.URI;
import java.nio.file.Files;
import java.util.List;
import java.util.concurrent.ExecutionException;
import javax.swing.BorderFactory;
import javax.swing.JButton;
import javax.swing.JCheckBox;
import javax.swing.JComboBox;
import javax.swing.JDialog;
import javax.swing.JFileChooser;
import javax.swing.JLabel;
import javax.swing.JOptionPane;
import javax.swing.JPanel;
import javax.swing.JScrollPane;
import javax.swing.JTextArea;
import javax.swing.JTextField;
import javax.swing.SwingWorker;
import javax.swing.filechooser.FileNameExtensionFilter;
import org.apache.jmeter.gui.GuiPackage;
import org.apache.jmeter.gui.action.Load;
import org.apache.jmeter.gui.tree.JMeterTreeNode;
import org.apache.jmeter.protocol.http.sampler.HTTPSamplerBase;
import org.apache.jmeter.save.SaveService;
import org.apache.jmeter.services.FileServer;
import org.apache.jorphan.collections.HashTree;

/**
 * Swing dialog inside JMeter GUI for running CorrelateIQ and loading final.jmx into the Test Plan.
 */
public final class CorrelateIQDialog extends JDialog {

    private final JTextField exeField = new JTextField(36);
    private final JTextField run1Field = new JTextField(36);
    private final JTextField run2Field = new JTextField(36);
    private final JCheckBox useOpenPlanCheck =
            new JCheckBox("Use currently open JMeter Test Plan (Transaction Controllers)");
    private final JTextField jmxField = new JTextField(36);
    private final JButton jmxBrowseBtn = new JButton("Browse...");
    private final JTextField inputsField = new JTextField(36);
    private final JComboBox<String> paramModeCombo =
            new JComboBox<String>(new String[] { "csv", "udv" });
    private final JTextField csvFileField = new JTextField("data/users.csv", 36);
    private final JTextField threadGroupField = new JTextField("SCR01", 36);
    private final JTextField includeHostsField = new JTextField("", 36);
    private final JTextField excludeHostsField = new JTextField("", 36);
    private final JTextField excludeMethodsField = new JTextField("OPTIONS", 36);
    private final JTextField outDirField = new JTextField(36);
    private final JCheckBox detectSameValueCheck =
            new JCheckBox("Detect same-value / daily tokens (same in both runs)", true);
    private final JCheckBox autoLoadCheck =
            new JCheckBox("Load generated final.jmx directly into JMeter", true);
    private final JTextArea logArea = new JTextArea(10, 62);
    private final JButton inspectBtn = new JButton("Inspect Filters");
    private final JButton startServerBtn = new JButton("Start Server");
    private final JButton stopServerBtn = new JButton("Stop Server");
    private final JButton openUiBtn = new JButton("Open Web UI");
    private final JLabel serverStatusLabel = new JLabel("Server: Checking...");
    private final JButton runBtn = new JButton("Correlate & Load");
    private final JButton openOutBtn = new JButton("Open Output Folder");
    private final JButton closeBtn = new JButton("Close");

    private File lastOutDir;

    private CorrelateIQDialog(Frame owner) {
        super(owner, "CorrelateIQ — Auto-Correlate & Parameterize", false);
        buildUi();
        pack();
        setMinimumSize(getSize());
        setLocationRelativeTo(owner);
        refreshServerStatusAsync();
    }

    public static void showDialog() {
        GuiPackage gui = GuiPackage.getInstance();
        Frame owner = (gui != null) ? gui.getMainFrame() : null;
        CorrelateIQDialog dlg = new CorrelateIQDialog(owner);
        dlg.setVisible(true);
    }

    private boolean openPlanHasHttpSamplers() {
        GuiPackage gui = GuiPackage.getInstance();
        if (gui == null || gui.getTreeModel() == null) {
            return false;
        }
        List<JMeterTreeNode> samplers = gui.getTreeModel().getNodesOfType(HTTPSamplerBase.class);
        return samplers != null && !samplers.isEmpty();
    }

    private void buildUi() {
        JPanel root = new JPanel(new BorderLayout(10, 10));
        root.setBorder(BorderFactory.createEmptyBorder(12, 12, 12, 12));

        JPanel form = new JPanel(new GridBagLayout());
        GridBagConstraints c = new GridBagConstraints();
        c.insets = new Insets(4, 4, 4, 4);
        c.fill = GridBagConstraints.HORIZONTAL;
        c.anchor = GridBagConstraints.WEST;

        exeField.setText(CorrelateIQRunner.findDefaultExecutable().getAbsolutePath());

        boolean hasSamplers = openPlanHasHttpSamplers();
        useOpenPlanCheck.setSelected(hasSamplers);
        jmxField.setEnabled(!hasSamplers);
        jmxBrowseBtn.setEnabled(!hasSamplers);
        useOpenPlanCheck.addActionListener(new ActionListener() {
            @Override
            public void actionPerformed(ActionEvent e) {
                boolean useOpen = useOpenPlanCheck.isSelected();
                jmxField.setEnabled(!useOpen);
                jmxBrowseBtn.setEnabled(!useOpen);
            }
        });

        int row = 0;
        addFileRow(form, c, row++, "CorrelateIQ CLI:", exeField, false, null, "Select executable");
        addFileRow(form, c, row++, "Run 1 XML JTL *:", run1Field, false,
                new FileNameExtensionFilter("JMeter XML JTL (*.xml, *.jtl)", "xml", "jtl"),
                "Select Run 1 XML");
        addFileRow(form, c, row++, "Run 2 XML JTL (opt):", run2Field, false,
                new FileNameExtensionFilter("JMeter XML JTL (*.xml, *.jtl)", "xml", "jtl"),
                "Select Run 2 XML (optional for same-day/single-run)");

        c.gridx = 0;
        c.gridy = row;
        c.weightx = 0;
        form.add(new JLabel("Transaction Map:"), c);
        c.gridx = 1;
        c.gridwidth = 2;
        c.weightx = 1;
        form.add(useOpenPlanCheck, c);
        c.gridwidth = 1;
        row++;

        c.gridx = 0;
        c.gridy = row;
        c.weightx = 0;
        form.add(new JLabel("Recorded JMX (opt):"), c);
        c.gridx = 1;
        c.weightx = 1;
        form.add(jmxField, c);
        c.gridx = 2;
        c.weightx = 0;
        jmxBrowseBtn.addActionListener(new ActionListener() {
            @Override
            public void actionPerformed(ActionEvent e) {
                chooseFile(jmxField, false,
                        new FileNameExtensionFilter("JMeter Script (*.jmx, *.xml)", "jmx", "xml"),
                        "Select Recorded Non-Correlated JMX");
            }
        });
        form.add(jmxBrowseBtn, c);
        row++;

        addFileRow(form, c, row++, "Inputs CSV (opt):", inputsField, false,
                new FileNameExtensionFilter("CSV (*.csv)", "csv"),
                "Select Optional Inputs CSV");

        c.gridx = 0;
        c.gridy = row;
        c.weightx = 0;
        form.add(new JLabel("Param Mode:"), c);
        c.gridx = 1;
        c.gridwidth = 2;
        c.weightx = 1;
        paramModeCombo.addActionListener(new ActionListener() {
            @Override
            public void actionPerformed(ActionEvent e) {
                csvFileField.setEnabled("csv".equals(String.valueOf(paramModeCombo.getSelectedItem())));
            }
        });
        form.add(paramModeCombo, c);
        c.gridwidth = 1;
        row++;

        c.gridx = 0;
        c.gridy = row;
        c.weightx = 0;
        form.add(new JLabel("CSV Data Path:"), c);
        c.gridx = 1;
        c.gridwidth = 2;
        c.weightx = 1;
        form.add(csvFileField, c);
        c.gridwidth = 1;
        row++;

        c.gridx = 0;
        c.gridy = row;
        c.weightx = 0;
        form.add(new JLabel("Thread Group:"), c);
        c.gridx = 1;
        c.gridwidth = 2;
        c.weightx = 1;
        form.add(threadGroupField, c);
        c.gridwidth = 1;
        row++;

        c.gridx = 0;
        c.gridy = row;
        c.weightx = 0;
        form.add(new JLabel("Include Hosts (opt):"), c);
        c.gridx = 1;
        c.gridwidth = 2;
        c.weightx = 1;
        includeHostsField.setToolTipText(
                "Domain, glob, or regex allowlist (e.g. spicejet.com, *spicejet*, .*spicejet\\.com.*)");
        form.add(includeHostsField, c);
        c.gridwidth = 1;
        row++;

        c.gridx = 0;
        c.gridy = row;
        c.weightx = 0;
        form.add(new JLabel("Exclude Hosts (opt):"), c);
        c.gridx = 1;
        c.gridwidth = 2;
        c.weightx = 1;
        excludeHostsField.setToolTipText(
                "Optional domain, glob, or regex override; blank uses built-in analytics/CDN filters");
        form.add(excludeHostsField, c);
        c.gridwidth = 1;
        row++;

        c.gridx = 0;
        c.gridy = row;
        c.weightx = 0;
        form.add(new JLabel("Exclude Methods:"), c);
        c.gridx = 1;
        c.gridwidth = 2;
        c.weightx = 1;
        form.add(excludeMethodsField, c);
        c.gridwidth = 1;
        row++;

        addFileRow(form, c, row++, "Output Folder:", outDirField, true, null,
                "Select Output Directory");

        c.gridx = 1;
        c.gridy = row;
        c.gridwidth = 2;
        form.add(detectSameValueCheck, c);
        c.gridwidth = 1;
        row++;

        c.gridx = 1;
        c.gridy = row;
        c.gridwidth = 2;
        form.add(autoLoadCheck, c);
        c.gridwidth = 1;

        root.add(form, BorderLayout.NORTH);

        logArea.setEditable(false);
        logArea.setFont(new Font(Font.MONOSPACED, Font.PLAIN, 12));
        JScrollPane scroll = new JScrollPane(logArea);
        scroll.setBorder(BorderFactory.createTitledBorder("Execution Log"));
        root.add(scroll, BorderLayout.CENTER);

        JPanel southPanel = new JPanel(new BorderLayout(8, 6));

        JPanel serverBar = new JPanel(new FlowLayout(FlowLayout.LEFT, 8, 0));
        stopServerBtn.setEnabled(false);
        openUiBtn.setEnabled(false);
        startServerBtn.addActionListener(new ActionListener() {
            @Override
            public void actionPerformed(ActionEvent e) {
                startServerAction();
            }
        });
        stopServerBtn.addActionListener(new ActionListener() {
            @Override
            public void actionPerformed(ActionEvent e) {
                stopServerAction();
            }
        });
        openUiBtn.addActionListener(new ActionListener() {
            @Override
            public void actionPerformed(ActionEvent e) {
                openWebUiBrowser();
            }
        });
        serverBar.add(startServerBtn);
        serverBar.add(stopServerBtn);
        serverBar.add(openUiBtn);
        serverBar.add(serverStatusLabel);

        JPanel actions = new JPanel(new FlowLayout(FlowLayout.RIGHT, 8, 0));
        openOutBtn.setEnabled(false);
        openOutBtn.addActionListener(new ActionListener() {
            @Override
            public void actionPerformed(ActionEvent e) {
                openOutputFolder();
            }
        });
        closeBtn.addActionListener(new ActionListener() {
            @Override
            public void actionPerformed(ActionEvent e) {
                dispose();
            }
        });
        inspectBtn.addActionListener(new ActionListener() {
            @Override
            public void actionPerformed(ActionEvent e) {
                inspectFiltersAction();
            }
        });
        runBtn.addActionListener(new ActionListener() {
            @Override
            public void actionPerformed(ActionEvent e) {
                startRun();
            }
        });

        actions.add(openOutBtn);
        actions.add(inspectBtn);
        actions.add(runBtn);
        actions.add(closeBtn);
        southPanel.add(serverBar, BorderLayout.NORTH);
        southPanel.add(actions, BorderLayout.SOUTH);
        root.add(southPanel, BorderLayout.SOUTH);

        setContentPane(root);
    }

    private void addFileRow(
            JPanel panel,
            GridBagConstraints c,
            int row,
            String label,
            final JTextField targetField,
            final boolean dirOnly,
            final FileNameExtensionFilter filter,
            final String dialogTitle) {
        c.gridx = 0;
        c.gridy = row;
        c.weightx = 0;
        panel.add(new JLabel(label), c);

        c.gridx = 1;
        c.weightx = 1;
        panel.add(targetField, c);

        c.gridx = 2;
        c.weightx = 0;
        JButton btn = new JButton("Browse...");
        btn.addActionListener(new ActionListener() {
            @Override
            public void actionPerformed(ActionEvent e) {
                chooseFile(targetField, dirOnly, filter, dialogTitle);
            }
        });
        panel.add(btn, c);
    }

    private void chooseFile(
            JTextField targetField,
            boolean dirOnly,
            FileNameExtensionFilter filter,
            String title) {
        JFileChooser fc = new JFileChooser();
        fc.setDialogTitle(title);
        if (dirOnly) {
            fc.setFileSelectionMode(JFileChooser.DIRECTORIES_ONLY);
        } else if (targetField == exeField) {
            fc.setFileSelectionMode(JFileChooser.FILES_AND_DIRECTORIES);
        } else {
            fc.setFileSelectionMode(JFileChooser.FILES_ONLY);
            if (filter != null) {
                fc.setFileFilter(filter);
            }
        }
        String existing = targetField.getText().trim();
        if (!existing.isEmpty()) {
            File f = new File(existing);
            fc.setCurrentDirectory(f.isDirectory() ? f : f.getParentFile());
        } else if (!run1Field.getText().trim().isEmpty()) {
            File r1 = new File(run1Field.getText().trim());
            if (r1.getParentFile() != null) {
                fc.setCurrentDirectory(r1.getParentFile());
            }
        }

        if (fc.showOpenDialog(this) == JFileChooser.APPROVE_OPTION) {
            File chosen = fc.getSelectedFile();
            if (targetField == exeField) {
                File resolved = CorrelateIQRunner.resolveExecutableFromInput(chosen);
                if (resolved != null) {
                    chosen = resolved;
                    CorrelateIQRunner.savePreferredExecutable(resolved);
                }
            }
            targetField.setText(chosen.getAbsolutePath());
            if (targetField == run1Field && outDirField.getText().trim().isEmpty()
                    && chosen.getParentFile() != null) {
                outDirField.setText(new File(chosen.getParentFile(), "correlateiq_out")
                        .getAbsolutePath());
            }
        }
    }

    private File exportOpenPlanIfNeeded() throws Exception {
        if (!useOpenPlanCheck.isSelected()) {
            String manual = jmxField.getText().trim();
            return manual.isEmpty() ? null : new File(manual);
        }
        GuiPackage gui = GuiPackage.getInstance();
        if (gui == null || gui.getTreeModel() == null || !openPlanHasHttpSamplers()) {
            appendLog("[Info] Open Test Plan has no HTTP Samplers; using heuristic Transaction grouping.\n");
            return null;
        }
        HashTree tree = gui.getTreeModel().getTestPlan();
        File tmpJmx = Files.createTempFile("correlateiq-open-plan-", ".jmx").toFile();
        try (FileOutputStream fos = new FileOutputStream(tmpJmx)) {
            SaveService.saveTree(tree, fos);
        }
        appendLog("[Info] Captured current JMeter Test Plan for Transaction Controllers.\n");
        return tmpJmx;
    }

    private File resolveExecutableForAction() {
        String raw = exeField.getText().trim();
        File resolved = raw.isEmpty() ? null : CorrelateIQRunner.resolveExecutableFromInput(new File(raw));
        if (resolved == null || !resolved.isFile()) {
            File auto = CorrelateIQRunner.findDefaultExecutable();
            resolved = CorrelateIQRunner.resolveExecutableFromInput(auto);
        }
        if (resolved != null && resolved.isFile()) {
            exeField.setText(resolved.getAbsolutePath());
            CorrelateIQRunner.savePreferredExecutable(resolved);
            return resolved;
        }
        JOptionPane.showMessageDialog(
                this,
                "CorrelateIQ CLI not found: " + raw
                        + "\n\nBrowse to correlateiq.exe (or select your .venv / CorrAI2 folder),\n"
                        + "or create .venv first:\n"
                        + "  python -m venv .venv && .venv\\Scripts\\pip install -e \".[api]\"",
                "Missing Executable",
                JOptionPane.ERROR_MESSAGE);
        return null;
    }

    private void inspectFiltersAction() {
        final File exe = resolveExecutableForAction();
        if (exe == null) {
            return;
        }
        final File run1 = new File(run1Field.getText().trim());
        final String run2Raw = run2Field.getText().trim();
        final File run2 = run2Raw.isEmpty() ? null : new File(run2Raw);
        if (!run1.isFile()) {
            JOptionPane.showMessageDialog(this, "Please select Run 1 XML JTL file first.",
                    "Missing JTL File", JOptionPane.ERROR_MESSAGE);
            return;
        }
        logArea.setText("");
        inspectBtn.setEnabled(false);
        runBtn.setEnabled(false);

        final RequestSpec spec = new RequestSpec(
                exe,
                run1,
                run2,
                null,
                null,
                new File(outDirField.getText().trim().isEmpty() ? "." : outDirField.getText().trim()),
                String.valueOf(paramModeCombo.getSelectedItem()),
                csvFileField.getText().trim(),
                threadGroupField.getText().trim(),
                detectSameValueCheck.isSelected(),
                includeHostsField.getText().trim(),
                excludeHostsField.getText().trim(),
                excludeMethodsField.getText().trim());

        SwingWorker<Void, String> worker = new SwingWorker<Void, String>() {
            @Override
            protected Void doInBackground() throws Exception {
                CorrelateIQRunner.inspectFilters(spec, new java.util.function.Consumer<String>() {
                    @Override
                    public void accept(String line) {
                        publish(line);
                    }
                });
                return null;
            }

            @Override
            protected void process(List<String> chunks) {
                for (String line : chunks) {
                    appendLog(line + "\n");
                }
            }

            @Override
            protected void done() {
                inspectBtn.setEnabled(true);
                runBtn.setEnabled(true);
                try {
                    get();
                } catch (InterruptedException | ExecutionException ex) {
                    Throwable cause = ex.getCause() != null ? ex.getCause() : ex;
                    appendLog("\n[Inspect Error] " + cause.getMessage() + "\n");
                }
            }
        };
        worker.execute();
    }

    private void startRun() {
        final File exe = resolveExecutableForAction();
        if (exe == null) {
            return;
        }
        final File run1 = new File(run1Field.getText().trim());
        final String run2Raw = run2Field.getText().trim();
        final File run2 = run2Raw.isEmpty() ? null : new File(run2Raw);
        String outRaw = outDirField.getText().trim();
        if (outRaw.isEmpty() && run1.getParentFile() != null) {
            outRaw = new File(run1.getParentFile(), "correlateiq_out").getAbsolutePath();
            outDirField.setText(outRaw);
        }
        final File outDir = new File(outRaw);
        final String inputsRaw = inputsField.getText().trim();
        final File inputsCsv = inputsRaw.isEmpty() ? null : new File(inputsRaw);
        final String mode = String.valueOf(paramModeCombo.getSelectedItem());
        final String csvRel = csvFileField.getText().trim();
        final String tgName = threadGroupField.getText().trim();
        final boolean detectSameValue = detectSameValueCheck.isSelected();

        if (!run1.isFile()) {
            JOptionPane.showMessageDialog(this, "Please select Run 1 XML JTL file.",
                    "Missing JTL File", JOptionPane.ERROR_MESSAGE);
            return;
        }
        if (run2 != null && !run2.isFile()) {
            JOptionPane.showMessageDialog(this, "Selected Run 2 XML JTL file not found:\n" + run2,
                    "Missing JTL File", JOptionPane.ERROR_MESSAGE);
            return;
        }

        CorrelateIQRunner.savePreferredExecutable(exe);
        logArea.setText("");
        runBtn.setEnabled(false);
        openOutBtn.setEnabled(false);

        final File recordedTempOrManual;
        final boolean deleteRecordedTemp;
        try {
            recordedTempOrManual = exportOpenPlanIfNeeded();
            deleteRecordedTemp = useOpenPlanCheck.isSelected() && recordedTempOrManual != null;
        } catch (Exception ex) {
            runBtn.setEnabled(true);
            JOptionPane.showMessageDialog(this,
                    "Failed to export open Test Plan: " + ex.getMessage(),
                    "Export Error", JOptionPane.ERROR_MESSAGE);
            return;
        }

        final RequestSpec spec = new RequestSpec(
                exe, run1, run2, recordedTempOrManual, inputsCsv, outDir, mode,
                csvRel, tgName, detectSameValue,
                includeHostsField.getText().trim(),
                excludeHostsField.getText().trim(),
                excludeMethodsField.getText().trim());

        SwingWorker<RunResult, String> worker = new SwingWorker<RunResult, String>() {
            @Override
            protected RunResult doInBackground() throws Exception {
                try {
                    return CorrelateIQRunner.execute(spec, new java.util.function.Consumer<String>() {
                        @Override
                        public void accept(String line) {
                            publish(line);
                        }
                    });
                } finally {
                    if (deleteRecordedTemp && recordedTempOrManual.exists()) {
                        recordedTempOrManual.delete();
                    }
                }
            }

            @Override
            protected void process(List<String> chunks) {
                for (String line : chunks) {
                    appendLog(line + "\n");
                }
            }

            @Override
            protected void done() {
                runBtn.setEnabled(true);
                try {
                    RunResult res = get();
                    if (res.exitCode != 0) {
                        appendLog("\n[Failed] CorrelateIQ exited with code " + res.exitCode + "\n");
                        JOptionPane.showMessageDialog(CorrelateIQDialog.this,
                                "CorrelateIQ finished with exit code " + res.exitCode
                                        + ". Check the execution log.",
                                "Correlation Failed", JOptionPane.ERROR_MESSAGE);
                        return;
                    }
                    lastOutDir = outDir;
                    openOutBtn.setEnabled(true);
                    appendLog("\n[Done] Generated: " + res.finalJmx.getAbsolutePath() + "\n");
                    if (autoLoadCheck.isSelected() && res.finalJmx.isFile()) {
                        loadIntoJMeter(res.finalJmx);
                    }
                } catch (InterruptedException | ExecutionException ex) {
                    Throwable cause = ex.getCause() != null ? ex.getCause() : ex;
                    appendLog("\n[Error] " + cause.getMessage() + "\n");
                    JOptionPane.showMessageDialog(CorrelateIQDialog.this,
                            "Error running CorrelateIQ: " + cause.getMessage(),
                            "Execution Error", JOptionPane.ERROR_MESSAGE);
                }
            }
        };
        worker.execute();
    }

    private void loadIntoJMeter(File finalJmx) {
        try {
            GuiPackage gui = GuiPackage.getInstance();
            if (gui == null) {
                return;
            }
            FileServer.getFileServer().setBaseForScript(finalJmx);
            HashTree loadedTree = SaveService.loadTree(finalJmx);
            boolean ok = Load.insertLoadedTree(ActionEvent.ACTION_PERFORMED, loadedTree, false);
            if (ok) {
                gui.setTestPlanFile(finalJmx.getAbsolutePath());
            }
            gui.updateCurrentGui();
            if (gui.getMainFrame() != null) {
                gui.getMainFrame().repaint();
            }
            appendLog("[JMeter] Loaded correlated Test Plan into GUI.\n");
        } catch (Exception ex) {
            appendLog("[Warning] Could not auto-load into JMeter: " + ex.getMessage() + "\n");
            JOptionPane.showMessageDialog(this,
                    "Generated script saved at:\n" + finalJmx.getAbsolutePath()
                            + "\n\nOpen it via File -> Open. Details: " + ex.getMessage(),
                    "Load Warning", JOptionPane.WARNING_MESSAGE);
        }
    }

    private void refreshServerStatusAsync() {
        SwingWorker<Boolean, Void> checker = new SwingWorker<Boolean, Void>() {
            @Override
            protected Boolean doInBackground() {
                return CorrelateIQRunner.isServerReachable(
                        CorrelateIQRunner.DEFAULT_SERVER_HOST,
                        CorrelateIQRunner.DEFAULT_SERVER_PORT);
            }

            @Override
            protected void done() {
                try {
                    boolean up = get();
                    updateServerUiState(up);
                } catch (Exception ex) {
                    updateServerUiState(false);
                }
            }
        };
        checker.execute();
    }

    private void updateServerUiState(boolean reachable) {
        boolean managed = CorrelateIQRunner.isManagedServerRunning();
        if (reachable) {
            String url = CorrelateIQRunner.getServerUrl();
            serverStatusLabel.setText("Server: Running (" + url + ")");
            startServerBtn.setEnabled(false);
            stopServerBtn.setEnabled(managed);
            openUiBtn.setEnabled(true);
        } else {
            serverStatusLabel.setText("Server: Stopped");
            startServerBtn.setEnabled(true);
            stopServerBtn.setEnabled(false);
            openUiBtn.setEnabled(false);
        }
    }

    private void startServerAction() {
        final File exe = resolveExecutableForAction();
        if (exe == null) {
            return;
        }
        CorrelateIQRunner.savePreferredExecutable(exe);
        startServerBtn.setEnabled(false);
        serverStatusLabel.setText("Server: Starting...");
        appendLog("[Server] Starting CorrelateIQ server at http://"
                + CorrelateIQRunner.DEFAULT_SERVER_HOST + ":"
                + CorrelateIQRunner.DEFAULT_SERVER_PORT + "...\n");

        SwingWorker<Boolean, String> worker = new SwingWorker<Boolean, String>() {
            @Override
            protected Boolean doInBackground() throws Exception {
                return CorrelateIQRunner.startServer(
                        exe,
                        CorrelateIQRunner.DEFAULT_SERVER_HOST,
                        CorrelateIQRunner.DEFAULT_SERVER_PORT,
                        new java.util.function.Consumer<String>() {
                            @Override
                            public void accept(String line) {
                                publish(line);
                            }
                        });
            }

            @Override
            protected void process(List<String> chunks) {
                for (String line : chunks) {
                    appendLog("[Server] " + line + "\n");
                }
            }

            @Override
            protected void done() {
                try {
                    boolean ok = get();
                    updateServerUiState(ok);
                    if (ok) {
                        appendLog("[Server] Ready at " + CorrelateIQRunner.getServerUrl() + "\n");
                        openWebUiBrowser();
                    }
                } catch (InterruptedException | ExecutionException ex) {
                    Throwable cause = ex.getCause() != null ? ex.getCause() : ex;
                    appendLog("[Server Error] " + cause.getMessage() + "\n");
                    updateServerUiState(false);
                    JOptionPane.showMessageDialog(CorrelateIQDialog.this,
                            "Failed to start CorrelateIQ server: " + cause.getMessage(),
                            "Server Start Error", JOptionPane.ERROR_MESSAGE);
                }
            }
        };
        worker.execute();
    }

    private void stopServerAction() {
        CorrelateIQRunner.stopServer();
        appendLog("[Server] Stopped managed CorrelateIQ server.\n");
        updateServerUiState(CorrelateIQRunner.isServerReachable(
                CorrelateIQRunner.DEFAULT_SERVER_HOST,
                CorrelateIQRunner.DEFAULT_SERVER_PORT));
    }

    private void openWebUiBrowser() {
        String url = CorrelateIQRunner.getServerUrl();
        try {
            if (Desktop.isDesktopSupported()) {
                Desktop.getDesktop().browse(new URI(url));
            }
        } catch (Exception ex) {
            appendLog("[Warning] Could not open browser for " + url + ": " + ex.getMessage() + "\n");
        }
    }

    private void openOutputFolder() {
        if (lastOutDir == null || !lastOutDir.isDirectory()) {
            return;
        }
        try {
            if (Desktop.isDesktopSupported()) {
                Desktop.getDesktop().open(lastOutDir);
            }
        } catch (Exception ex) {
            appendLog("[Warning] Could not open folder: " + ex.getMessage() + "\n");
        }
    }

    private void appendLog(String text) {
        logArea.append(text);
        logArea.setCaretPosition(logArea.getDocument().getLength());
    }
}
