"""Continuity-corrected count CDF with an atom at zero."""
import numpy as np


def scale(mean,sd,minutes,minute_sd):
    # Recent game variance includes role changes. Shrink toward a counting
    # process plus uncertainty from the minutes projection.
    return np.sqrt(.4*sd**2+.6*(mean+(mean*minute_sd/np.maximum(minutes,8))**2)+.35)


def probabilities(mean,width,line,residuals=None):
    line = np.asarray(line)
    if np.any(line<.5):
        raise ValueError('line must be at least 0.5')

    def cdf(edge):
        z = (edge-mean)/width
        raw = 1/(1+np.exp(-1.7*np.clip(z,-35,35)))
        if residuals is None or len(residuals)<100:
            return raw
        return .1*raw+.9*np.searchsorted(residuals,z)/len(residuals)

    under = cdf(np.ceil(line)-.5)
    top = cdf(np.floor(line)+.5)
    return 1-top,under,top-under
