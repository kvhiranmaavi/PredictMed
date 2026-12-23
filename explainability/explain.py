import numpy as np


def permutation_shap(row,bg,score,seed=42,pairs=6):
    """Average probability increments along random paths and their reversals."""
    rng=np.random.default_rng(seed)
    n=len(row)
    orders=np.array([rng.permutation(n) for _ in range(pairs)])
    orders=np.vstack((orders,orders[:,::-1]))
    # At step j replace coordinates whose rank is strictly below j.
    mask=orders.argsort(axis=1)[:,None,None,:]<np.arange(n+1)[None,:,None,None]
    hybrids=np.where(mask,row,bg)
    values=score(hybrids.reshape(-1,n)).reshape(len(orders),n+1,len(bg)).mean(axis=2)
    increments=np.diff(values,axis=1)
    return np.take_along_axis(increments,orders.argsort(axis=1),axis=1).mean(axis=0)
