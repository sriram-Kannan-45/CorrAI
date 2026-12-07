package com.corrai.realtime.jmeter;

import com.corrai.realtime.jmeter.LiveModels.ExtractorSpec;
import com.corrai.realtime.jmeter.LiveModels.ReplacementSpec;
import com.corrai.realtime.jmeter.LiveModels.SampleAnalysisResponse;
import java.lang.reflect.InvocationTargetException;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Enumeration;
import java.util.Iterator;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import javax.swing.SwingUtilities;
import javax.swing.tree.TreeNode;
import org.apache.jmeter.config.Argument;
import org.apache.jmeter.config.Arguments;
import org.apache.jmeter.extractor.BoundaryExtractor;
import org.apache.jmeter.extractor.HtmlExtractor;
import org.apache.jmeter.extractor.RegexExtractor;
import org.apache.jmeter.extractor.json.jsonpath.JSONPostProcessor;
import org.apache.jmeter.gui.GuiPackage;
import org.apache.jmeter.gui.tree.JMeterTreeModel;
import org.apache.jmeter.gui.tree.JMeterTreeNode;
import org.apache.jmeter.protocol.http.control.Header;
import org.apache.jmeter.protocol.http.control.HeaderManager;
import org.apache.jmeter.protocol.http.sampler.HTTPSamplerBase;
import org.apache.jmeter.protocol.http.util.HTTPArgument;
import org.apache.jmeter.testelement.AbstractScopedTestElement;
import org.apache.jmeter.testelement.TestElement;
import org.apache.jmeter.testelement.property.JMeterProperty;

/**
 * Applies incremental JMeter Test Plan mutations (creating extractors and replacing dynamic values)
 * and supports exact per-correlation revert.
 */
public final class LiveTreeMutator {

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
     * Summary counts returned by applying one {@link SampleAnalysisResponse}.
     */
    public static final class ApplyOutcome {
        public int extractorsAdded;
        public int replacementsApplied;
        public final List<String> notes = new ArrayList<>();
    }

    public ApplyOutcome applyAnalysis(
            JMeterTreeModel treeModel,
            SampleAnalysisResponse response,
            Map<String, JMeterTreeNode> samplerNodesById,
            List<MutationRecord> history) {
        final ApplyOutcome outcome = new ApplyOutcome();
        if (treeModel == null || response == null) {
            return outcome;
        }

        runOnTreeThread(
                () -> {
                    for (ExtractorSpec spec : response.addExtractors) {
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
                                outcome.extractorsAdded++;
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
                        }
                    }

                    GuiPackage gui = GuiPackage.getInstance();
                    if (gui != null && gui.getMainFrame() != null) {
                        gui.updateCurrentGui();
                    }
                });
        return outcome;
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
        Enumeration<TreeNode> children = sourceNode.children();
        while (children.hasMoreElements()) {
            TreeNode childObj = children.nextElement();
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
        for (String needle : needles) {
            if (!needle.isEmpty() && path.contains(needle) && !path.contains(rep.replacement)) {
                sampler.setPath(path.replace(needle, rep.replacement));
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
        for (Argument arg : orderedArgs) {
            String current = arg.getValue();
            if (current == null || current.isEmpty()) {
                continue;
            }
            for (String needle : needles) {
                if (!needle.isEmpty() && current.contains(needle)) {
                    String updated = current.replace(needle, rep.replacement);
                    if (!updated.equals(current)) {
                        arg.setValue(updated);
                        if (arg instanceof HTTPArgument && !rep.replacement.isEmpty()) {
                            // Keep AlwaysEncoded intact unless replacement is raw body
                        }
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
        Enumeration<TreeNode> children = targetNode.children();
        while (children.hasMoreElements()) {
            TreeNode childObj = children.nextElement();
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
