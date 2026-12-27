"""Optional OIDC access-token validation; manual tenant membership is explicit."""
import os
from dataclasses import dataclass
from urllib.parse import urlparse

import jwt

@dataclass(frozen=True)
class OIDCConfig:
    issuer: str
    audience: str
    jwks_url: str
    client_id: str
    scope: str = "actvern:admin"

    @classmethod
    def from_environment(cls):
        names=("ACTVERN_OIDC_ISSUER","ACTVERN_OIDC_AUDIENCE","ACTVERN_OIDC_JWKS_URL","ACTVERN_OIDC_CLIENT_ID")
        values=[os.environ.get(name,"") for name in names]
        if not any(values):
            return None
        if not all(values):
            raise ValueError("All four OIDC issuer, audience, JWKS URL and client ID settings are required")
        for url in (values[0],values[2]):
            parsed=urlparse(url)
            if parsed.scheme!="https" or not parsed.hostname or parsed.username or parsed.password:
                raise ValueError("OIDC issuer and JWKS URL must be trusted HTTPS URLs")
        return cls(*values,scope=os.environ.get("ACTVERN_OIDC_SCOPE","actvern:admin"))

class OIDCVerifier:
    def __init__(self,config,signing_keys=None):
        self.config=config
        self.jwks=signing_keys or jwt.PyJWKClient(config.jwks_url,timeout=5,cache_keys=False,lifespan=300)
    def verify(self,token):
        header = jwt.get_unverified_header(token)
        if header.get("alg") != "RS256" or not isinstance(header.get("kid", ""), str):
            raise jwt.InvalidTokenError("Unsupported access token header")
        key=self.jwks.get_signing_key_from_jwt(token)
        claims=jwt.decode(token,key.key,algorithms=["RS256"],issuer=self.config.issuer,
                          audience=self.config.audience,options={"require":["exp","iss","sub","aud"]})
        scope=claims.get("scope",claims.get("scp",""))
        if not isinstance(scope,str) or self.config.scope not in scope.split():
            raise jwt.InvalidTokenError("Required API scope missing")
        subject=claims.get("sub")
        if not isinstance(subject,str) or not subject or len(subject)>255:
            raise jwt.InvalidTokenError("Invalid subject")
        return claims
