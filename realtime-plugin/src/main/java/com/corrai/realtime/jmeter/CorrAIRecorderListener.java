package com.corrai.realtime.jmeter;

import java.io.Serializable;
import org.apache.jmeter.engine.util.NoThreadClone;
import org.apache.jmeter.gui.GuiPackage;
import org.apache.jmeter.gui.tree.JMeterTreeModel;
import org.apache.jmeter.samplers.Remoteable;
import org.apache.jmeter.samplers.SampleEvent;
import org.apache.jmeter.samplers.SampleListener;
import org.apache.jmeter.testelement.AbstractTestElement;
import org.apache.jmeter.testelement.TestStateListener;

/**
 * JMeter listener attached under {@code HTTP(S) Test Script Recorder} to forward live recorded
 * HTTP samples and proxy start/stop lifecycle events into {@link RealTimeCorrelationController}.
 */
public class CorrAIRecorderListener extends AbstractTestElement
        implements SampleListener, TestStateListener, Serializable, NoThreadClone, Remoteable {

    private static final long serialVersionUID = 1L;

    @Override
    public void testStarted() {
        testStarted("");
    }

    @Override
    public void testStarted(String host) {
        JMeterTreeModel model =
                GuiPackage.getInstance() != null ? GuiPackage.getInstance().getTreeModel() : null;
        RealTimeCorrelationController.getInstance().onRecordingStarted(model);
    }

    @Override
    public void testEnded() {
        testEnded("");
    }

    @Override
    public void testEnded(String host) {
        RealTimeCorrelationController.getInstance().onRecordingStopped();
    }

    @Override
    public void sampleOccurred(SampleEvent e) {
        if (e == null || e.getResult() == null) {
            return;
        }
        JMeterTreeModel model =
                GuiPackage.getInstance() != null ? GuiPackage.getInstance().getTreeModel() : null;
        RealTimeCorrelationController.getInstance().onSampleOccurred(model, e.getResult());
    }

    @Override
    public void sampleStarted(SampleEvent e) {}

    @Override
    public void sampleStopped(SampleEvent e) {}
}
