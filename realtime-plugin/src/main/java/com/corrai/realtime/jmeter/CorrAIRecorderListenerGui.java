package com.corrai.realtime.jmeter;

import java.awt.BorderLayout;
import java.awt.FlowLayout;
import java.awt.Window;
import javax.swing.BorderFactory;
import javax.swing.JButton;
import javax.swing.JCheckBox;
import javax.swing.JLabel;
import javax.swing.JPanel;
import javax.swing.SwingUtilities;
import org.apache.jmeter.testelement.TestElement;
import org.apache.jmeter.visualizers.gui.AbstractListenerGui;

/**
 * JMeter GUI component for {@link CorrAIRecorderListener}, allowing users to inspect status or
 * open the one-click CorrAI Real-Time dialog directly from the Test Plan tree.
 */
public class CorrAIRecorderListenerGui extends AbstractListenerGui {

    private static final long serialVersionUID = 1L;
    private static final String LABEL = "CorrAI Real-Time Auto-Correlator";

    private final JCheckBox autoEnabledCheck =
            new JCheckBox("Auto-correlate live while recording", true);
    private final JLabel liveStatsLabel = new JLabel("Status: Idle");

    @SuppressWarnings("this-escape")
    public CorrAIRecorderListenerGui() {
        super();
        initUi();
    }

    @Override
    public String getStaticLabel() {
        return LABEL;
    }

    @Override
    public String getLabelResource() {
        return "corrai_realtime_listener";
    }

    @Override
    public TestElement createTestElement() {
        CorrAIRecorderListener listener = new CorrAIRecorderListener();
        modifyTestElement(listener);
        return listener;
    }

    @Override
    public void configure(TestElement element) {
        super.configure(element);
        RealTimeCorrelationController ctrl = RealTimeCorrelationController.getInstance();
        autoEnabledCheck.setSelected(ctrl.isAutoEnabled());
        refreshStats();
    }

    @Override
    public void modifyTestElement(TestElement element) {
        configureTestElement(element);
        if (element != null) {
            element.setProperty("corrai.auto_enabled", autoEnabledCheck.isSelected());
        }
    }

    private void initUi() {
        setLayout(new BorderLayout(0, 8));
        setBorder(makeBorder());
        add(makeTitlePanel(), BorderLayout.NORTH);

        JPanel body = new JPanel(new BorderLayout(8, 8));
        body.setBorder(BorderFactory.createTitledBorder("Real-Time Correlation Status"));

        JPanel row = new JPanel(new FlowLayout(FlowLayout.LEFT, 10, 6));
        autoEnabledCheck.addActionListener(
                e -> {
                    RealTimeCorrelationController.getInstance()
                            .setAutoEnabled(autoEnabledCheck.isSelected());
                    refreshStats();
                });

        JButton openDialogBtn = new JButton("Open CorrAI Live Window...");
        openDialogBtn.addActionListener(
                e -> {
                    Window owner = SwingUtilities.getWindowAncestor(this);
                    CorrAILiveDialog.showSingleton(owner);
                });

        row.add(autoEnabledCheck);
        row.add(openDialogBtn);
        body.add(row, BorderLayout.NORTH);
        body.add(liveStatsLabel, BorderLayout.CENTER);
        add(body, BorderLayout.CENTER);
    }

    private void refreshStats() {
        RealTimeCorrelationController ctrl = RealTimeCorrelationController.getInstance();
        String status =
                ctrl.isRecordingActive()
                        ? ("Recording & correlating on port "
                                + ctrl.getActiveProxyPort()
                                + " | Kept: "
                                + ctrl.getKeptCount()
                                + " | Correlations: "
                                + ctrl.getCorrelationsSnapshot().size())
                        : ("Idle | Auto-arm enabled: "
                                + (ctrl.isAutoEnabled() ? "Yes" : "No")
                                + " | Correlations: "
                                + ctrl.getCorrelationsSnapshot().size());
        liveStatsLabel.setText(status);
    }
}
