import { builderFieldsSchema } from '../state/builderCatalog';
import access from './builderAccess.fixture.json';

export default {
  platformOnly: builderFieldsSchema.parse(access.platformOnly),
  structure: builderFieldsSchema.parse(access.structure),
  revoked: builderFieldsSchema.parse(access.revoked),
};
