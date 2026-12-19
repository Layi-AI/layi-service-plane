from odoo import api, models
from odoo.exceptions import AccessDenied
from odoo.http import request, session as native_session
from odoo.http.session import save_session
from odoo.tools import config
from .. import authority, relay
class LayiBrowserPerson(models.Model):
    _inherit = 'layi.workspace.mapping'

    @classmethod
    def _current_scope(cls, mapping):
        company = mapping.company_id
        config_value=config.get('layi_workspace_auth.native_database_ref')
        if mapping.native_database_ref != config_value or mapping.service_key not in ('sales', 'marketing') or mapping.customer_project_id:
            raise AccessDenied('Exact configured direct service scope is required')
        granted, actual = mapping.with_user(mapping.native_user_id)._validate_company_grants(mapping.service_key, 'browse', company_uuid=company.layi_company_uuid)
        mapping._check_direct_service_user(granted)
        for required in (mapping.proof_issuer, mapping.proof_subject, mapping.provisioned_by_user_id, mapping.registration_evidence):
            if not required:
                raise AccessDenied('Complete registered human identity/provision evidence required')
        if mapping.proof_issuer not in config.get('layi_workspace_auth.human_oidc_issuers','').split():
            raise AccessDenied('Trusted issuer revoked')
        if (mapping.provisioned_by_user_id != config.get('layi_workspace_auth.provisioning_actor_user_id')
                or mapping.proof_claim_type == 'configured_local_credential' and not config.get('layi_workspace_auth.allow_local_human_provisioning')):
            raise AccessDenied('Registered provisioner or test authority revoked')
        selection = {'companyId':mapping.company_id.layi_company_uuid, 'applicationId':mapping.application_id,
                     'bindingId':relay.service_binding_id(mapping.service_key),
                     'nativeDatabaseRef':mapping.native_database_ref,
                     'actorUserId':mapping.actor_user_id, 'serviceKey':mapping.service_key}
        member = authority.current_member_http(selection)
        if not isinstance(member, dict) or member.get('accepted') is not True or member.get('roles') != list(mapping.mapped_roles):
            raise AccessDenied('Human current group/member role is revoked')
        if (member.get('issuer') != mapping.proof_issuer or member.get('subject') != mapping.proof_subject):
            raise AccessDenied('Current human does not match immutable provider issuer/subject')
        if member.get('identityClaimType') != mapping.proof_claim_type or member.get('provisionedByUserId') != mapping.provisioned_by_user_id or member.get('mappingEvidenceRef') != mapping.registration_evidence:
            raise AccessDenied('Native registration provenance differs from authoritative member')
        return granted, actual, mapping


class LayiActualBrowserSession(models.AbstractModel):
    _name = 'layi.workspace.browser.session'
    _description = 'Current mapped native human browser session'

    @api.model
    def verify_current_person(self):
        if request.env.su or not request.session.uid or request.session.uid != request.env.uid or not request.session.context.get('layi_native_mapping_id'):
            raise AccessDenied('Only a checked Layi native session may enter a curated workspace')
        context = request.session.context
        mapping = self.env['layi.workspace.mapping'].browse(context['layi_native_mapping_id']).exists()
        if (not mapping or mapping.native_user_id.id != request.env.uid
                or context.get('layi_actor_user_id') != mapping.actor_user_id
                or context.get('layi_application_id') != mapping.application_id
                or context.get('layi_service_key') != mapping.service_key
                or context.get('layi_binding_id') != relay.service_binding_id(mapping.service_key)
                or context.get('layi_native_database_ref') != mapping.native_database_ref
                or context.get('layi_issuer') != mapping.proof_issuer
                or context.get('layi_subject') != mapping.proof_subject
                or request.session.login != mapping.native_user_id.login):
            raise AccessDenied('Stored native session identity differs from its exact mapped employee')
        user, company, mapping = self.env['layi.workspace.mapping']._current_scope(mapping)
        if user != request.env.user or company != request.env.company or request.env.companies != company:
            raise AccessDenied('Current mapped native role or company changed')
        return mapping


class LayiMappedBrowserSessionHelper(models.AbstractModel):
    _name = 'layi.workspace.native.member.session'
    _description = 'Verified consumed handoff to an ordinary native employee browser session'

    @api.model
    def authenticate_mapping(self, assertion, token_hash):
        if not config.get('layi_workspace_auth.interactive_handoff'):
            raise AccessDenied('Interactive browser admission unavailable')
        claims = relay.decode_and_verify(assertion, relay.decode_key(), token_hash)
        consumed = self.env['layi.workspace.handoff']._consume({'command': relay.build_consume_command(claims), 'assertion': assertion})
        context, mapping = self.env['layi.workspace.handoff']._validate_response(consumed, relay.build_consume_command(claims))
        user, company, mapping = self.env['layi.workspace.mapping']._current_scope(mapping)
        if user.id != context['odooNativeUserId']:
            raise AccessDenied('Real consumed context identity mismatch')
        if request.session.uid:
            prior = request.session.context
            if (not prior.get('layi_native_mapping_id') or prior.get('layi_actor_user_id') != mapping.actor_user_id
                    or prior.get('layi_application_id') != mapping.application_id
                    or prior.get('layi_native_database_ref') != mapping.native_database_ref
                    or prior.get('layi_issuer') != mapping.proof_issuer or prior.get('layi_subject') != mapping.proof_subject
                    or prior.get('allowed_company_ids') != company.ids):
                raise AccessDenied('Existing workspace belongs to a different identity or application')
        request.layi_browser_mapping = mapping
        auth_info = native_session.authenticate(request.session, request.env, {'type':'layi_workspace_assertion','login':user.login})
        if auth_info['uid'] != user.id or request.session.uid != user.id:
            raise AccessDenied('No real mapped person native interaction')
        request.session.context.update({'layi_native_mapping_id':mapping.id,'layi_actor_user_id':mapping.actor_user_id,
            'layi_application_id':mapping.application_id,'layi_native_database_ref':mapping.native_database_ref,
            'layi_service_key':mapping.service_key,'layi_binding_id':relay.service_binding_id(mapping.service_key),
            'layi_issuer':mapping.proof_issuer,'layi_subject':mapping.proof_subject,'allowed_company_ids':company.ids})
        request.update_env(user=user, context={'lang':user.lang or 'en_US','tz':user.tz or False, 'allowed_company_ids':company.ids}, su=False)
        request.session.db = request.env.cr.dbname
        request.session.can_save = True
        save_session(request, request.env)
        return user, company

    @api.model
    def current(self):
        mapping = self.env['layi.workspace.browser.session'].verify_current_person()
        return mapping.native_user_id, mapping.company_id, mapping


class LayiPilotAuthenticatedUser(models.Model):
    _inherit='res.users'

    def _check_credentials(self, credential, env):
        if credential.get('type') != 'layi_workspace_assertion':
            return super()._check_credentials(credential,env)
        mapping=getattr(request,'layi_browser_mapping',None)
        if (not mapping or len(mapping) != 1 or mapping.native_user_id != self.env.user
                or not config.get('layi_workspace_auth.interactive_handoff')):
            raise AccessDenied('Only the internally verified native employee proof is accepted')
        self.env['layi.workspace.mapping']._current_scope(mapping)
        return {'uid': self.env.uid, 'auth_method':'layi_workspace_assertion','mfa':'skip'}
