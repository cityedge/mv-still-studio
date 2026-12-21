"""EfRLFN 4x inference adapted from MV Clip Generator. See LICENSE."""
import hashlib
import io
import torch
import torch.nn.functional as F

NAME = "EfRLFN-4x-model.pt"
SHA256 = "56a43a1071c447083f236a91e145b909d1a33beaeb0fc6ddf9f1c88b71620e1c"


def verified(path):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError("Unexpected weights (SHA-256): " + NAME)
    return data


class Scaler:
    def __init__(self, path, device):
        tensors = torch.load(io.BytesIO(verified(path)), map_location="cpu", weights_only=True)
        tensors = tensors.get("params_ema", tensors.get("params", tensors))
        self.device = device
        self.params = {k: v.to(device=device, dtype=torch.float16,
                               memory_format=torch.channels_last if v.ndim == 4 else torch.preserve_format)
                       for k, v in tensors.items()}

    def conv(self,name,x):
        kernel=self.params[name+'.weight']
        return F.conv2d(x,kernel,self.params[name+'.bias'],padding=kernel.shape[-1]//2)

    def efrlfn(self,x):
        skip=self.conv('conv_1',x)
        y=skip
        for i in range(1,7):
            block=f'block_{i}.'
            z=y
            for k in range(1,4):
                z=self.conv(block+f'c{k}_r',z).tanh_()
            z=self.conv(block+'c5',z.add_(y))
            attention=F.conv1d(z.mean((2,3)).unsqueeze(1),self.params[block+'eca.conv.weight'],padding=1)
            y=z.mul_(attention.sigmoid_().view(1,-1,1,1))
        low=self.conv('conv_2',y.add_(skip))
        return F.pixel_shuffle(self.conv('upsampler.0',low),4)

    @torch.inference_mode()
    def render(self, raw, width, height, rect, ow, oh):
        rgb = torch.frombuffer(bytearray(raw), dtype=torch.uint8).view(1, height, width, 3)
        x = rgb.permute(0, 3, 1, 2).to(self.device, torch.float16).div_(255.)
        y = self.efrlfn(x)
        left, top, cw, ch = rect
        crop = y[:, :, top*4:(top+ch)*4, left*4:(left+cw)*4]
        y = F.interpolate(crop.clamp_(0, 1).float(), size=(oh, ow),
                          mode="bicubic", align_corners=False, antialias=True)
        if not torch.isfinite(y).all().item():
            raise ValueError("EfRLFN returned non-finite values")
        y = y.clamp_(0, 1).mul_(255.).round_().to(torch.uint8)
        return y[0].permute(1, 2, 0).contiguous().cpu().numpy().tobytes()
